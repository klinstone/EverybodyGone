import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Bot,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  Play,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Wrench,
} from 'lucide-react';
import { adminDev, getAdminState, hostAction } from '../api';
import { HeaderBar } from '../components/HeaderBar';
import { EPILOGUE_REASON_LABEL, formatDaysFromHours, PHASE_LABEL } from '../labels';
import type { AdminLLMAttempt, AdminStateView } from '../types';
import { useRoomSocket } from '../useRoomSocket';

function AttemptTable({ title, attempts }: { title: string; attempts?: AdminLLMAttempt[] }) {
  if (!attempts || attempts.length === 0) return null;
  return (
    <div className="space-y-1.5">
      <div className="text-amberlamp font-semibold">{title}</div>
      <div className="overflow-x-auto rounded-lg border border-edge bg-surface">
        <table className="w-full text-left text-[11px] font-mono">
          <thead className="border-b border-edge text-mist">
            <tr>
              <th className="px-2.5 py-1.5">stage</th>
              <th className="px-2.5 py-1.5">model</th>
              <th className="px-2.5 py-1.5">mode</th>
              <th className="px-2.5 py-1.5">http</th>
              <th className="px-2.5 py-1.5">time</th>
              <th className="px-2.5 py-1.5">tokens (in/out)</th>
              <th className="px-2.5 py-1.5 text-amber-200">reasoning_tokens</th>
              <th className="px-2.5 py-1.5">error</th>
            </tr>
          </thead>
          <tbody>
            {attempts.map((a, idx) => (
              <tr key={idx} className="border-b border-edge/50 last:border-0 text-slate-200">
                <td className="px-2.5 py-1.5">{a.stage}</td>
                <td className="px-2.5 py-1.5">{a.model}</td>
                <td className="px-2.5 py-1.5">{a.response_mode}</td>
                <td className="px-2.5 py-1.5">{a.status_code ?? '—'}</td>
                <td className="px-2.5 py-1.5">{a.latency_ms} ms</td>
                <td className="px-2.5 py-1.5">
                  {a.prompt_tokens ?? '—'} / {a.completion_tokens ?? '—'}
                </td>
                <td className="px-2.5 py-1.5 text-amber-200 font-semibold">
                  {a.reasoning_tokens ?? 0}
                </td>
                <td className="px-2.5 py-1.5 text-rose-300 max-w-xs truncate">
                  {a.error || '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function AdminPage() {
  const initialRoom = useMemo(() => {
    const p = new URLSearchParams(window.location.search);
    return (p.get('room') || localStorage.getItem('ew_host_room') || '').toUpperCase().trim();
  }, []);

  const [roomInput, setRoomInput] = useState(initialRoom);
  const [roomCode, setRoomCode] = useState<string | null>(initialRoom || null);
  const [data, setData] = useState<AdminStateView | null>(null);
  const [expandedTurn, setExpandedTurn] = useState<number | null>(null);
  const [showRawState, setShowRawState] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async (code: string) => {
    setError(null);
    try {
      const res = await getAdminState(code);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось загрузить комнату');
    }
  }, []);

  useEffect(() => {
    if (roomCode) {
      const url = new URL(window.location.href);
      url.searchParams.set('room', roomCode);
      window.history.replaceState({}, '', url.toString());
      void load(roomCode);
    }
  }, [roomCode, load]);

  const { connected } = useRoomSocket<AdminStateView>({
    roomCode,
    role: 'admin',
    onState: useCallback((next: AdminStateView) => {
      setData(next);
      setError(null);
    }, []),
    onError: useCallback((msg: string) => setError(msg), []),
  });

  const handleDev = async (action: 'add_bot' | 'autofill_bots') => {
    if (!roomCode) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await adminDev(roomCode, { action });
      setData(res.admin);
      setNotice(
        action === 'add_bot'
          ? `Добавлен бот ${res.bot_id}`
          : `Автозаполнено заявок ботов: ${res.filled ?? 0}`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка dev-действия');
    } finally {
      setBusy(false);
    }
  };

  const handleHost = async (
    action:
      | 'start_game'
      | 'force_resolve'
      | 'retry_resolve'
      | 'next_turn'
      | 'rollback_turn'
      | 'trigger_epilogue',
  ) => {
    if (!roomCode) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await hostAction(roomCode, { action });
      await load(roomCode);
      setNotice(`Выполнено: ${action}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка действия');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-void pb-16">
      <HeaderBar
        title="ПУСТОЙ МИР · ADMIN"
        roomCode={roomCode}
        connected={connected}
        showConnection={Boolean(roomCode)}
      />

      <main className="mx-auto max-w-7xl px-4 py-6 space-y-6">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (roomInput.trim()) {
              setRoomCode(roomInput.trim().toUpperCase());
            }
          }}
          className="card p-4 flex flex-col sm:flex-row gap-3 items-stretch sm:items-end"
        >
          <label className="flex-1 space-y-1 text-sm">
            <span className="text-mist">Код комнаты для отладки</span>
            <input
              value={roomInput}
              onChange={(e) => setRoomInput(e.target.value.toUpperCase())}
              placeholder="ABCDEF"
              className="w-full font-mono uppercase tracking-widest"
            />
          </label>
          <button type="submit" className="btn-primary">
            Открыть
          </button>
          {roomCode && (
            <button
              type="button"
              onClick={() => void load(roomCode)}
              className="btn-secondary"
            >
              <RefreshCw className="h-4 w-4" />
              Обновить
            </button>
          )}
        </form>

        {error && (
          <div className="rounded-xl border border-crimson/50 bg-crimson/10 px-4 py-3 text-sm text-rose-200">
            {error}
          </div>
        )}
        {notice && (
          <div className="rounded-xl border border-signal/50 bg-signal/10 px-4 py-2.5 text-sm text-emerald-200">
            {notice}
          </div>
        )}

        {data && (
          <>
            {/* Solo-test toolbar */}
            <section className="card p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-lg font-semibold flex items-center gap-2 text-slate-100">
                  <Wrench className="h-5 w-5 text-amberlamp" />
                  Инструменты соло-тестирования
                </h2>
                <div className="flex flex-wrap items-center gap-2">
                  {data.state.pending_rolls && (
                    <span className="badge border-amberlamp/60 bg-amberlamp/20 text-amber-100">
                      pending_rolls сохранены
                    </span>
                  )}
                  {data.state.sandbox_mode && (
                    <span className="badge border-sky-400/50 bg-sky-500/15 text-sky-100">
                      sandbox_mode
                    </span>
                  )}
                  <span className="badge border-amberlamp/40 bg-amberlamp/10 text-amber-200">
                    {PHASE_LABEL[data.state.phase]} · Ход {data.state.turn} ·{' '}
                    {data.state.elapsed_hours}ч / {data.state.target_hours}ч
                  </span>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-xs font-mono">
                <div className="panel px-3 py-2">
                  <div className="text-mist">target_hours</div>
                  <div className="text-slate-100">
                    {data.state.target_hours} ч ({formatDaysFromHours(data.state.target_hours)})
                  </div>
                </div>
                <div className="panel px-3 py-2">
                  <div className="text-mist">sandbox_mode</div>
                  <div className={data.state.sandbox_mode ? 'text-sky-200' : 'text-slate-300'}>
                    {String(data.state.sandbox_mode)}
                  </div>
                </div>
                <div className="panel px-3 py-2">
                  <div className="text-mist">epilogue_reason</div>
                  <div className="text-amber-200 truncate">
                    {data.state.epilogue_reason
                      ? `${data.state.epilogue_reason} (${EPILOGUE_REASON_LABEL[data.state.epilogue_reason]})`
                      : 'null'}
                  </div>
                </div>
                <div className="panel px-3 py-2">
                  <div className="text-mist">log_filename</div>
                  <div className="text-emerald-200 truncate" title={data.state.log_filename}>
                    {data.state.log_filename || '—'}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleDev('add_bot')}
                  className="btn-primary"
                >
                  <Bot className="h-4 w-4" />
                  Добавить тестового бота
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleDev('autofill_bots')}
                  className="btn-success"
                >
                  <Sparkles className="h-4 w-4" />
                  Автозаполнить заявки ботов
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleHost('start_game')}
                  className="btn-secondary"
                >
                  <Play className="h-4 w-4" />
                  Start
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleHost('force_resolve')}
                  className="btn-secondary"
                >
                  Force Resolve
                </button>
                {data.state.pending_rolls && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleHost('retry_resolve')}
                    className="btn-success"
                  >
                    <RefreshCw className="h-4 w-4" />
                    Retry Resolve
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleHost('next_turn')}
                  className="btn-secondary"
                >
                  Next Turn
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleHost('rollback_turn')}
                  className="btn-secondary"
                >
                  <RotateCcw className="h-4 w-4" />
                  Rollback
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void handleHost('trigger_epilogue')}
                  className="btn-danger"
                >
                  Epilogue
                </button>
              </div>
            </section>

            {/* Quick player links + exact resources */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <section className="card p-5 space-y-3">
                <h3 className="font-semibold text-slate-100">
                  Игроки и быстрые ссылки на /play
                </h3>
                {data.state.players.length === 0 ? (
                  <p className="text-sm text-mist">Пока никого нет.</p>
                ) : (
                  <div className="space-y-2">
                    {data.state.players.map((p) => (
                      <div
                        key={p.id}
                        className="panel p-3 flex items-center justify-between gap-3 text-sm"
                      >
                        <div className="min-w-0">
                          <div className="font-medium text-slate-100 truncate">
                            [{p.id}] {p.name}{' '}
                            {p.is_bot && <span className="text-xs text-mist">(бот)</span>}
                            {p.is_afk && <span className="text-xs text-amber-200"> (AFK)</span>}
                          </div>
                          <div className="text-xs text-mist font-mono truncate">
                            {p.status} · HP {p.hp} · stress {p.stress} · loc {p.location_id} · token:{' '}
                            {p.token}
                          </div>
                        </div>
                        {p.token && (
                          <a
                            href={`/play?room=${data.state.room_code}&token=${encodeURIComponent(p.token)}`}
                            target="_blank"
                            rel="noreferrer"
                            className="btn-secondary py-1.5 px-3 text-xs min-h-[36px] shrink-0"
                          >
                            Открыть
                            <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="card p-5 space-y-4">
                <div>
                  <h3 className="font-semibold text-slate-100 mb-2">
                    Точные ресурсы локаций
                  </h3>
                  <div className="space-y-2">
                    {data.state.locations.map((loc) => (
                      <div key={loc.id} className="panel p-3 text-xs font-mono space-y-1">
                        <div className="text-sm font-sans font-semibold text-slate-100">
                          {loc.name} ({loc.id})
                        </div>
                        <div className="text-amber-200">
                          еда: {loc.resources.food_rations} · вода: {loc.resources.water_rations} ·
                          мед: {loc.resources.meds}
                        </div>
                        <div className="text-mist">stash: {loc.stash.join(', ') || '—'}</div>
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <h3 className="font-semibold text-amber-200 mb-2">secret_log</h3>
                  {data.state.secret_log.length === 0 ? (
                    <p className="text-xs text-mist">Пусто.</p>
                  ) : (
                    <ul className="space-y-1 text-xs font-mono text-amber-100 list-disc pl-5">
                      {data.state.secret_log.map((s, i) => (
                        <li key={i}>{s}</li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <h3 className="font-semibold text-slate-100 mb-2">
                    canon_facts ({data.state.canon_facts.length}/35)
                  </h3>
                  {data.state.canon_facts.length === 0 ? (
                    <p className="text-xs text-mist">Пусто.</p>
                  ) : (
                    <ul className="space-y-1 text-xs text-slate-300 list-disc pl-5">
                      {data.state.canon_facts.map((f, i) => (
                        <li key={i}>{f}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </section>
            </div>

            {/* Turns log (actions, rolls, narrative, llm_trace_json + reasoning_tokens) */}
            <section className="card p-5 space-y-3">
              <h3 className="text-lg font-semibold text-slate-100">
                Лог ходов (таблица turns · {data.turns.length})
              </h3>
              {data.turns.length === 0 ? (
                <p className="text-sm text-mist">Ходов ещё не было.</p>
              ) : (
                <div className="space-y-2">
                  {data.turns.map((turn) => {
                    const isOpen = expandedTurn === turn.id;
                    const trace = turn.llm_trace;
                    const totalReasoningTokens =
                      (trace?.arbiter_attempts || []).reduce(
                        (s, a) => s + (a.reasoning_tokens || 0),
                        0,
                      ) +
                      (trace?.narrator_attempts || []).reduce(
                        (s, a) => s + (a.reasoning_tokens || 0),
                        0,
                      ) +
                      (trace?.attempts || []).reduce(
                        (s, a) => s + (a.reasoning_tokens || 0),
                        0,
                      );

                    return (
                      <div key={turn.id} className="panel overflow-hidden">
                        <button
                          type="button"
                          onClick={() => setExpandedTurn(isOpen ? null : turn.id)}
                          className="w-full px-4 py-3 flex items-center justify-between gap-3 text-left text-sm"
                        >
                          <div className="flex items-center gap-3 flex-wrap">
                            <span className="font-mono font-bold text-amber-200">
                              #{turn.id} · Ход {turn.turn_number}
                            </span>
                            <span
                              className={`badge ${
                                turn.status === 'completed'
                                  ? 'border-signal/50 bg-signal/15 text-emerald-200'
                                  : turn.status === 'failed'
                                  ? 'border-crimson/50 bg-crimson/15 text-rose-200'
                                  : 'border-amber-400/40 bg-amber-500/10 text-amber-200'
                              }`}
                            >
                              {turn.status}
                            </span>
                            {totalReasoningTokens > 0 && (
                              <span className="badge border-amberlamp/40 bg-amberlamp/10 text-amber-200 font-mono">
                                reasoning: {totalReasoningTokens} tok
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-2 text-xs text-mist">
                            <span className="hidden sm:inline font-mono">{turn.created_at}</span>
                            {isOpen ? (
                              <ChevronUp className="h-4 w-4" />
                            ) : (
                              <ChevronDown className="h-4 w-4" />
                            )}
                          </div>
                        </button>

                        {isOpen && (
                          <div className="border-t border-edge p-4 space-y-3 bg-void text-xs font-mono">
                            <AttemptTable
                              title="Попытки Арбитра"
                              attempts={trace?.arbiter_attempts}
                            />
                            <AttemptTable
                              title="Попытки Рассказчика"
                              attempts={trace?.narrator_attempts}
                            />
                            <AttemptTable
                              title="Попытки (ошибка)"
                              attempts={trace?.attempts}
                            />
                            <div>
                              <div className="text-amberlamp font-semibold mb-1">actions_json</div>
                              <pre className="overflow-x-auto max-h-60 rounded-lg border border-edge bg-surface p-3 text-slate-200">
                                {JSON.stringify(turn.actions, null, 2)}
                              </pre>
                            </div>
                            <div>
                              <div className="text-amberlamp font-semibold mb-1">rolls_json</div>
                              <pre className="overflow-x-auto max-h-60 rounded-lg border border-edge bg-surface p-3 text-slate-200">
                                {JSON.stringify(turn.rolls, null, 2)}
                              </pre>
                            </div>
                            <div>
                              <div className="text-amberlamp font-semibold mb-1">narrative_json</div>
                              <pre className="overflow-x-auto max-h-60 rounded-lg border border-edge bg-surface p-3 text-slate-200">
                                {JSON.stringify(turn.narrative, null, 2)}
                              </pre>
                            </div>
                            <div>
                              <div className="text-amberlamp font-semibold mb-1">llm_trace_json</div>
                              <pre className="overflow-x-auto max-h-96 rounded-lg border border-edge bg-surface p-3 text-slate-200">
                                {JSON.stringify(turn.llm_trace, null, 2)}
                              </pre>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* Full raw GameState JSON */}
            <section className="card overflow-hidden">
              <button
                type="button"
                onClick={() => setShowRawState((v) => !v)}
                className="w-full px-5 py-4 flex items-center justify-between text-left font-semibold text-slate-100"
              >
                <span>Полный сырой GameState JSON</span>
                {showRawState ? (
                  <ChevronUp className="h-5 w-5" />
                ) : (
                  <ChevronDown className="h-5 w-5" />
                )}
              </button>
              {showRawState && (
                <pre className="border-t border-edge bg-void p-4 overflow-x-auto max-h-[600px] text-xs font-mono text-slate-200">
                  {JSON.stringify(data.state, null, 2)}
                </pre>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}

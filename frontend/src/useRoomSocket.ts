import { useCallback, useEffect, useRef, useState } from 'react';
import { getRoomState } from './api';
import type { CountdownStartedEvent, RollsReadyEvent } from './types';

interface Options<T> {
  roomCode: string | null;
  role: 'host' | 'player' | 'admin';
  token?: string | null;
  onState: (data: T) => void;
  onRollsReady?: (rolls: RollsReadyEvent) => void;
  onCountdownStarted?: (ev: CountdownStartedEvent) => void;
  onCountdownCancelled?: () => void;
  onError?: (message: string) => void;
}

export function useRoomSocket<T>({
  roomCode,
  role,
  token,
  onState,
  onRollsReady,
  onCountdownStarted,
  onCountdownCancelled,
  onError,
}: Options<T>) {
  const [connected, setConnected] = useState(false);
  const onStateRef = useRef(onState);
  const onRollsRef = useRef(onRollsReady);
  const onCountdownStartRef = useRef(onCountdownStarted);
  const onCountdownCancelRef = useRef(onCountdownCancelled);
  const onErrorRef = useRef(onError);
  onStateRef.current = onState;
  onRollsRef.current = onRollsReady;
  onCountdownStartRef.current = onCountdownStarted;
  onCountdownCancelRef.current = onCountdownCancelled;
  onErrorRef.current = onError;

  const refreshState = useCallback(async () => {
    if (!roomCode) return;
    if (role === 'player' && !token) return;
    try {
      const data = await getRoomState<T>(roomCode, role, token);
      onStateRef.current(data);
    } catch (err) {
      onErrorRef.current?.(err instanceof Error ? err.message : 'Не удалось обновить состояние');
    }
  }, [roomCode, role, token]);

  useEffect(() => {
    if (!roomCode) return;
    if (role === 'player' && !token) return;

    let cancelled = false;
    let ws: WebSocket | null = null;
    let retryTimer: number | null = null;
    let pingTimer: number | null = null;
    let retryDelay = 1200;

    const connect = () => {
      if (cancelled) return;
      const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
      const q = new URLSearchParams({ role });
      if (token) q.set('token', token);
      const url = `${protocol}://${window.location.host}/ws/${encodeURIComponent(roomCode)}?${q.toString()}`;
      ws = new WebSocket(url);

      ws.onopen = () => {
        if (cancelled) return;
        setConnected(true);
        retryDelay = 1200;
        pingTimer = window.setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: 'ping' }));
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg?.type === 'state_updated') {
            onStateRef.current(msg.data as T);
          } else if (msg?.type === 'rolls_ready') {
            onRollsRef.current?.(msg.data as RollsReadyEvent);
          } else if (msg?.type === 'countdown_started') {
            onCountdownStartRef.current?.(msg.data as CountdownStartedEvent);
          } else if (msg?.type === 'countdown_cancelled') {
            onCountdownCancelRef.current?.();
          } else if (msg?.type === 'error') {
            onErrorRef.current?.(msg.data?.message || 'Ошибка сервера');
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = (ev) => {
        setConnected(false);
        if (pingTimer !== null) {
          window.clearInterval(pingTimer);
          pingTimer = null;
        }
        if (cancelled || ev.code === 4401 || ev.code === 4404) {
          if (ev.code === 4401) {
            onErrorRef.current?.('Сессия игрока недействительна. Войдите заново.');
          }
          return;
        }
        retryTimer = window.setTimeout(connect, retryDelay);
        retryDelay = Math.min(8000, retryDelay * 1.5);
      };

      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        void refreshState();
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      cancelled = true;
      setConnected(false);
      document.removeEventListener('visibilitychange', handleVisibility);
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      if (pingTimer !== null) window.clearInterval(pingTimer);
      ws?.close();
    };
  }, [roomCode, role, token, refreshState]);

  return { connected, refreshState };
}

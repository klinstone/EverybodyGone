import type {
  AdminStateView,
  EpilogueSecretsResponse,
  Gender,
  HostStateView,
  PlayerSkills,
  PlayerStateView,
  Squad,
} from './types';

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
  });
  if (!response.ok) {
    let detail = `Ошибка ${response.status}`;
    try {
      const errBody = await response.json();
      if (typeof errBody?.detail === 'string') {
        detail = errBody.detail;
      }
    } catch {
      // keep generic error
    }
    throw new Error(detail);
  }
  return response.json() as Promise<T>;
}

export async function getPublicConfig(): Promise<{ public_base_url: string }> {
  return requestJson('/api/config');
}

export async function createRoom(params: {
  start_datetime: string | null;
  region: string;
  target_years: number;
  target_months: number;
  target_days: number;
  pvp_enabled: boolean;
}): Promise<{ room_code: string; state: HostStateView }> {
  return requestJson('/api/rooms', {
    method: 'POST',
    body: JSON.stringify(params),
  });
}

export async function getRoomState<T>(
  code: string,
  role: 'host' | 'player' | 'admin',
  token?: string | null,
): Promise<T> {
  const q = new URLSearchParams({ role });
  if (token) q.set('token', token);
  return requestJson<T>(`/api/rooms/${encodeURIComponent(code)}/state?${q.toString()}`);
}

export async function joinRoom(
  code: string,
  payload: {
    name: string;
    age: number | null;
    gender: Gender;
    skills: PlayerSkills;
    carried: string[];
    existing_token?: string | null;
  },
): Promise<{ player_id: string; player_token: string; state: PlayerStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/join`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updateProfile(
  code: string,
  payload: {
    token: string;
    name?: string;
    age?: number | null;
    gender?: Gender;
    skills?: PlayerSkills;
    carried?: string[];
  },
): Promise<{ player_id: string; state: PlayerStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/profile`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  });
}

export async function leaveRoom(
  code: string,
  token: string,
): Promise<{ ok: boolean; state: HostStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/leave`, {
    method: 'POST',
    body: JSON.stringify({ token }),
  });
}

export async function createSquad(
  code: string,
  token: string,
  goal_text: string,
): Promise<{ squad: Squad; state: PlayerStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/squads`, {
    method: 'POST',
    body: JSON.stringify({ token, goal_text }),
  });
}

export async function editSquad(
  code: string,
  squadId: string,
  token: string,
  goal_text: string,
): Promise<{ squad: Squad; state: PlayerStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/squads/${encodeURIComponent(squadId)}`, {
    method: 'PUT',
    body: JSON.stringify({ token, goal_text }),
  });
}

export async function kickFromSquad(
  code: string,
  squadId: string,
  token: string,
  player_id: string,
): Promise<{ state: PlayerStateView }> {
  return requestJson(
    `/api/rooms/${encodeURIComponent(code)}/squads/${encodeURIComponent(squadId)}/kick`,
    {
      method: 'POST',
      body: JSON.stringify({ token, player_id }),
    },
  );
}

export async function joinSquad(
  code: string,
  token: string,
  squad_id: string | null,
): Promise<{ state: PlayerStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/squads/join`, {
    method: 'POST',
    body: JSON.stringify({ token, squad_id }),
  });
}

export async function deleteSquad(
  code: string,
  squadId: string,
  token: string,
): Promise<{ state: PlayerStateView }> {
  const q = new URLSearchParams({ token });
  return requestJson(
    `/api/rooms/${encodeURIComponent(code)}/squads/${encodeURIComponent(squadId)}?${q.toString()}`,
    { method: 'DELETE' },
  );
}

export async function submitTurn(
  code: string,
  payload: {
    token: string;
    squad_id?: string | null;
    action_text?: string;
    secret_intent?: string;
    is_ready: boolean;
  },
): Promise<{ countdown_started: boolean; state: PlayerStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/submit`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function hostAction(
  code: string,
  payload: {
    action:
      | 'start_game'
      | 'next_turn'
      | 'force_resolve'
      | 'retry_resolve'
      | 'rollback_turn'
      | 'toggle_afk'
      | 'trigger_epilogue'
      | 'continue_sandbox'
      | 'set_step_hours';
    step_hours?: number;
    player_id?: string;
    is_afk?: boolean;
  },
): Promise<{ state: HostStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/host/action`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function getEpilogueSecrets(code: string): Promise<EpilogueSecretsResponse> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/epilogue/secrets`);
}

export async function getAdminState(code: string): Promise<AdminStateView> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/admin`);
}

export async function adminDev(
  code: string,
  payload: { action: 'add_bot' | 'autofill_bots'; name?: string },
): Promise<{ bot_id?: string; bot_token?: string; filled?: number; admin: AdminStateView }> {
  return requestJson(`/api/rooms/${encodeURIComponent(code)}/admin/dev`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

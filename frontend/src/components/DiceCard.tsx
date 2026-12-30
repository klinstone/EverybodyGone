import { Dices, Lock } from 'lucide-react';
import { ROLL_BAND_CLASS, ROLL_BAND_LABEL } from '../labels';
import type { HostPublicRoll, RollResult } from '../types';

interface DiceCardProps {
  roll: RollResult | HostPublicRoll;
  privateBadge?: boolean;
  hostSanitized?: boolean;
  compact?: boolean;
}

function isFullRoll(roll: RollResult | HostPublicRoll): roll is RollResult {
  return 'natural_roll' in roll && 'modifiers' in roll;
}

export function DiceCard({
  roll,
  privateBadge = false,
  hostSanitized = false,
  compact = false,
}: DiceCardProps) {
  const full = !hostSanitized && isFullRoll(roll) ? roll : null;
  const isCrit = full
    ? full.natural_roll <= 2 || full.natural_roll >= 99
    : 'is_crit' in roll
    ? roll.is_crit
    : roll.roll_band === 'critical_fail' || roll.roll_band === 'critical_success';

  const mods: string[] = [];
  if (full) {
    if (full.modifiers.help !== 0) {
      mods.push(`помощь +${full.modifiers.help}`);
    }
    if (full.modifiers.state !== 0) {
      mods.push(`состояние ${full.modifiers.state}`);
    }
    if (full.modifiers.secret !== 0) {
      mods.push(`секрет ${full.modifiers.secret}`);
    }
  }

  return (
    <div
      className={`rounded-2xl border p-4 ${
        privateBadge
          ? 'border-amberlamp/50 bg-amberlamp/10'
          : 'border-edge bg-panel'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-xs text-mist">
            {privateBadge ? (
              <span className="badge border-amberlamp/60 bg-amberlamp/20 text-amber-100">
                <Lock className="h-3 w-3" />
                Только у вас
              </span>
            ) : (
              <Dices className="h-4 w-4 text-amberlamp shrink-0" />
            )}
            <span className="truncate font-medium text-slate-200">{roll.label}</span>
          </div>
          {full && !compact && mods.length > 0 && (
            <p className="mt-1.5 text-xs text-mist">Модификаторы: {mods.join(' · ')}</p>
          )}
        </div>

        <div className="text-right shrink-0">
          <div className="font-mono text-2xl font-bold leading-none text-slate-50">
            {roll.effective_roll}
          </div>
          {full && (
            <div className="mt-1 text-[11px] font-mono text-mist">
              nat: {full.natural_roll}
              {full.modifier_total !== 0
                ? ` (${full.modifier_total > 0 ? '+' : ''}${full.modifier_total})`
                : ''}
            </div>
          )}
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between gap-2">
        <span className={`badge ${ROLL_BAND_CLASS[roll.roll_band]}`}>
          {ROLL_BAND_LABEL[roll.roll_band]}
        </span>
        {isCrit && (
          <span
            className={`badge font-bold ${
              roll.roll_band === 'critical_fail'
                ? 'border-rose-400 bg-rose-500/30 text-rose-100'
                : 'border-amberlamp bg-amberlamp/30 text-amber-100'
            }`}
          >
            {full ? `КРИТ! (nat ${full.natural_roll})` : 'КРИТ!'}
          </span>
        )}
      </div>
    </div>
  );
}

import { Dices, Lock } from 'lucide-react';
import { ROLL_BAND_CLASS, ROLL_BAND_LABEL } from '../labels';
import type { RollResult } from '../types';

interface DiceCardProps {
  roll: RollResult;
  privateBadge?: boolean;
  compact?: boolean;
}

export function DiceCard({ roll, privateBadge = false, compact = false }: DiceCardProps) {
  const mods: string[] = [];
  if (roll.modifiers.mode !== 0) mods.push(`режим ${roll.modifiers.mode > 0 ? '+' : ''}${roll.modifiers.mode}`);
  if (roll.modifiers.help !== 0) mods.push(`помощь +${roll.modifiers.help}`);
  if (roll.modifiers.state !== 0) mods.push(`состояние ${roll.modifiers.state}`);
  if (roll.modifiers.secret !== 0) mods.push(`тайна ${roll.modifiers.secret}`);
  if (roll.modifiers.dog !== 0) mods.push(`чутьё +${roll.modifiers.dog}`);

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
          {!compact && mods.length > 0 && (
            <p className="mt-1.5 text-xs text-mist">Модификаторы: {mods.join(' · ')}</p>
          )}
        </div>

        <div className="text-right shrink-0">
          <div className="font-mono text-2xl font-bold leading-none text-slate-50">
            {roll.effective_roll}
          </div>
          <div className="mt-1 text-[11px] font-mono text-mist">
            d100: {roll.natural_roll}
            {roll.modifier_total !== 0
              ? ` (${roll.modifier_total > 0 ? '+' : ''}${roll.modifier_total})`
              : ''}
          </div>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between gap-2">
        <span className={`badge ${ROLL_BAND_CLASS[roll.roll_band]}`}>
          {ROLL_BAND_LABEL[roll.roll_band]}
        </span>
        {(roll.natural_roll <= 2 || roll.natural_roll >= 99) && (
          <span className="text-[11px] text-amber-200 font-medium">
            Натуральный бросок: {roll.natural_roll}
          </span>
        )}
      </div>
    </div>
  );
}

import { useEffect, useState } from 'react';
import { Dices, Lock } from 'lucide-react';
import { ROLL_BAND_CLASS, ROLL_BAND_LABEL } from '../labels';
import type { HostPublicRoll, RollResult } from '../types';

interface DiceCardProps {
  roll: RollResult | HostPublicRoll;
  privateBadge?: boolean;
  hostSanitized?: boolean;
  compact?: boolean;
  rolling?: boolean;
  justRevealed?: boolean;
}

function isFullRoll(roll: RollResult | HostPublicRoll): roll is RollResult {
  return 'natural_roll' in roll && 'modifiers' in roll;
}

function randomD100(): number {
  return Math.floor(Math.random() * 100) + 1;
}

/**
 * Computes the next tick delay for the dice roll animation:
 * - 0..600 ms: rapid spin (~55 ms)
 * - 600..4200 ms: smooth deceleration over ~3.6 seconds up to ~440 ms
 * - >4200 ms: steady slow cruise (440 ms) until the turn result arrives
 */
function nextSpinDelayMs(elapsedMs: number): number {
  const fastEnd = 600;
  const decelEnd = 4200;
  const minDelay = 55;
  const maxDelay = 440;
  if (elapsedMs <= fastEnd) return minDelay;
  if (elapsedMs >= decelEnd) return maxDelay;
  const t = (elapsedMs - fastEnd) / (decelEnd - fastEnd);
  const eased = t * t;
  return Math.round(minDelay + (maxDelay - minDelay) * eased);
}

export function DiceCard({
  roll,
  privateBadge = false,
  hostSanitized = false,
  compact = false,
  rolling = false,
  justRevealed = false,
}: DiceCardProps) {
  const [displayNum, setDisplayNum] = useState<number>(() => randomD100());

  useEffect(() => {
    if (!rolling) return;
    let cancelled = false;
    let timerId: number | null = null;
    const startedAt = Date.now();

    const tick = () => {
      if (cancelled) return;
      setDisplayNum(randomD100());
      const delay = nextSpinDelayMs(Date.now() - startedAt);
      timerId = window.setTimeout(tick, delay);
    };

    setDisplayNum(randomD100());
    timerId = window.setTimeout(tick, nextSpinDelayMs(0));

    return () => {
      cancelled = true;
      if (timerId !== null) window.clearTimeout(timerId);
    };
  }, [rolling]);

  const full = !hostSanitized && isFullRoll(roll) ? roll : null;
  const hasModifiers = Boolean(full && full.modifier_total !== 0);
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
      className={`rounded-2xl border transition-all duration-300 ${
        compact ? 'p-3' : 'p-4'
      } ${
        privateBadge
          ? 'border-amberlamp/50 bg-amberlamp/10'
          : justRevealed
          ? 'border-amberlamp bg-amberlamp/15 shadow-[0_0_24px_rgba(229,154,56,0.35)]'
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
              <Dices
                className={`h-4 w-4 text-amberlamp shrink-0 ${rolling ? 'animate-pulse' : ''}`}
              />
            )}
            <span className="truncate font-medium text-slate-200">{roll.label}</span>
          </div>
          {!rolling && full && !compact && mods.length > 0 && (
            <p className="mt-1.5 text-xs text-mist">Модификаторы: {mods.join(' · ')}</p>
          )}
        </div>

        <div className="text-right shrink-0">
          <div
            className={`font-mono font-bold leading-none tabular-nums transition-transform duration-200 ${
              compact ? 'text-2xl' : 'text-3xl'
            } ${
              rolling
                ? 'text-amber-200/90'
                : justRevealed
                ? 'text-amber-100 scale-110'
                : 'text-slate-50'
            }`}
          >
            {rolling ? displayNum : roll.effective_roll}
          </div>
          {!rolling && hasModifiers && full && (
            <div className="mt-1 text-[11px] font-mono text-mist">
              Изначально: {full.natural_roll}
            </div>
          )}
        </div>
      </div>

      <div className="mt-2.5 flex items-center justify-between gap-2">
        {rolling ? (
          <span className="badge border-amberlamp/40 bg-amberlamp/10 text-amber-200 animate-pulse">
            Бросок…
          </span>
        ) : (
          <>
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
                КРИТ!
              </span>
            )}
          </>
        )}
      </div>
    </div>
  );
}

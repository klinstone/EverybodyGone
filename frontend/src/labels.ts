import type {
  Difficulty,
  GamePhase,
  ResourceLevel,
  RollBand,
  Season,
  SkillKey,
  TimeOfDay,
} from './types';

export const STEP_OPTIONS: Array<{ hours: number; label: string; short: string }> = [
  { hours: 4, label: '4 часа', short: '4ч' },
  { hours: 12, label: '12 часов', short: '12ч' },
  { hours: 24, label: '1 день', short: '1д' },
  { hours: 72, label: '3 дня', short: '3д' },
  { hours: 168, label: '1 неделя', short: '1нед' },
  { hours: 720, label: '1 месяц', short: '1мес' },
];

export const ROLE_TAGS: string[] = [
  'Помогаю',
  'За рулём',
  'На стрёме',
  'Ищу припасы',
];

export const SKILL_LABELS: Record<SkillKey, string> = {
  driving: 'Вождение',
  medicine: 'Медицина',
  mechanics: 'Механика',
  electronics: 'Электроника',
  crafting: 'Ремесло',
  survival: 'Выживание',
};

export const SKILL_KEYS: SkillKey[] = [
  'driving',
  'medicine',
  'mechanics',
  'electronics',
  'crafting',
  'survival',
];

export const RESOURCE_LEVEL_LABEL: Record<ResourceLevel, string> = {
  empty: 'Нет',
  critical: 'Критично',
  low: 'Мало',
  enough: 'Хватает',
  abundant: 'В избытке',
};

export const RESOURCE_LEVEL_CLASS: Record<ResourceLevel, string> = {
  empty: 'text-rose-300 border-rose-500/40 bg-rose-500/10',
  critical: 'text-rose-200 border-rose-400/40 bg-rose-500/15',
  low: 'text-amber-200 border-amber-400/40 bg-amber-500/10',
  enough: 'text-emerald-200 border-emerald-500/40 bg-emerald-500/10',
  abundant: 'text-teal-200 border-teal-400/40 bg-teal-500/10',
};

export const SEASON_LABEL: Record<Season, string> = {
  winter: 'Зима',
  spring: 'Весна',
  summer: 'Лето',
  autumn: 'Осень',
};

export const TIME_OF_DAY_LABEL: Record<TimeOfDay, string> = {
  morning: 'Утро',
  day: 'День',
  evening: 'Вечер',
  night: 'Ночь',
};

export const DIFFICULTY_LABEL: Record<Difficulty, string> = {
  easy: 'Лёгкая (+15)',
  realistic: 'Реализм (0)',
  hardcore: 'Хардкор (−15)',
};

export const PHASE_LABEL: Record<GamePhase, string> = {
  LOBBY: 'Лобби',
  PLANNING: 'Планирование',
  RESOLVING: 'Расчёт хода',
  REVIEW: 'Итог хода',
  EPILOGUE: 'Эпилог',
};

export const ROLL_BAND_LABEL: Record<RollBand, string> = {
  critical_fail: 'Крит. провал',
  fail: 'Провал',
  fail_with_silver_lining: 'Провал с плюсом',
  success_with_cost: 'Успех с ценой',
  success: 'Успех',
  critical_success: 'Крит. успех',
};

export const ROLL_BAND_CLASS: Record<RollBand, string> = {
  critical_fail: 'border-rose-500/60 bg-rose-500/20 text-rose-100',
  fail: 'border-rose-400/40 bg-rose-500/10 text-rose-200',
  fail_with_silver_lining: 'border-amber-400/40 bg-amber-500/10 text-amber-200',
  success_with_cost: 'border-amber-300/40 bg-amber-500/15 text-amber-100',
  success: 'border-emerald-400/40 bg-emerald-500/15 text-emerald-100',
  critical_success: 'border-amberlamp bg-amberlamp/25 text-amber-100',
};

export const INFRA_VALUE_LABEL: Record<string, string> = {
  online: 'Работает',
  unstable: 'Перебои',
  degraded: 'Деградация',
  cooling: 'Остывает',
  low_pressure: 'Слабый напор',
  offline: 'Отключено',
  pipes_burst: 'Трубы лопнули',
  fresh: 'Свежее',
  perishables_spoiling: 'Портится',
  perishables_rotten: 'Протухло',
  canned_only: 'Только консервы',
  degrading: 'Стареет',
  unreliable: 'Ненадёжно',
  gelled: 'Загустел (мороз)',
  dead: 'Непригодно',
  viable: 'Норма',
  low_evaporation_cold: 'Слабо испаряется',
};

export const HAZARD_LABEL: Record<string, string> = {
  wrecked_traffic: 'Заторы и брошенные авто',
  local_fires: 'Локальные пожары',
  pests: 'Грызуны и насекомые',
  feral_dogs: 'Бродячие стаи',
  structural_decay: 'Разрушение зданий',
};

export const SOURCE_LABEL: Record<string, string> = {
  central: 'Центр. отопление',
  stove_wood: 'Печь',
  gas_heater: 'Газ. обогрев',
  tap: 'Водопровод',
  well: 'Колодец',
  river: 'Река',
  rain_filter: 'Дождевой фильтр',
  grid: 'Горсеть',
  generator: 'Генератор',
  solar: 'Солнечные панели',
  none: 'Нет',
};

export const FUEL_LABEL: Record<string, string> = {
  gasoline: 'Бензин',
  diesel: 'Дизель',
  lpg: 'Газ (LPG)',
};

export const CONDITION_LABEL: Record<string, string> = {
  ok: 'Исправна',
  damaged: 'Повреждена',
  broken: 'Сломана',
};

export function stepHoursLabel(hours: number): string {
  const found = STEP_OPTIONS.find((o) => o.hours === hours);
  return found ? found.label : `${hours} ч`;
}

export function infraToneClass(value: string): string {
  if (['online', 'fresh', 'viable'].includes(value)) {
    return 'text-emerald-300 border-emerald-500/35 bg-emerald-500/10';
  }
  if (['unstable', 'degraded', 'cooling', 'low_pressure', 'perishables_spoiling', 'degrading', 'low_evaporation_cold', 'unreliable'].includes(value)) {
    return 'text-amber-200 border-amber-400/35 bg-amber-500/10';
  }
  return 'text-rose-200 border-rose-500/40 bg-rose-500/15';
}

import { Dices, Package, Shield, Sparkles, UserX, Users, Zap } from 'lucide-react';
import { HeaderBar } from '../components/HeaderBar';

export function InfoPage() {
  return (
    <div className="min-h-screen bg-void pb-14">
      <HeaderBar title="ПУСТОЙ МИР · СПРАВКА" />
      <main className="mx-auto max-w-4xl px-4 py-8 space-y-6">
        <div className="space-y-2">
          <h1 className="text-3xl font-extrabold tracking-tight text-slate-50">
            Правила и устройство мира
          </h1>
          <p className="text-mist">
            Краткая памятка для игроков и ведущего перед партией.
          </p>
        </div>

        <section className="card p-6 space-y-3">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Shield className="h-5 w-5" />
            Суть мира и жёсткий канон
          </h2>
          <ul className="space-y-2 text-sm sm:text-base text-slate-200 list-disc pl-5 leading-relaxed">
            <li>
              В один момент на всей Земле исчезли абсолютно все люди, кроме участников вашей партии.
              Животные, техника, здания и запасы остались на своих местах.
            </li>
            <li>
              <strong>Абсолютное одиночество:</strong> других выживших людей нет и появиться не
              может. Любой шум, дым или свет — это автоматика, короткие замыкания, пожары от забытых
              приборов, животные или зацикленные записи.
            </li>
            <li>
              Игра стартует с выбранной ведущим даты и времени (на отметке{' '}
              <strong>4 часа</strong> после исчезновения). Режим баланса единый, стартовый стресс{' '}
              <span className="font-mono text-amber-200">35</span>. Смерть персонажа окончательна.
            </li>
            <li>
              <strong>Цель партии и песочница:</strong> ведущий задаёт целевой срок выживания (в
              годах, месяцах и днях). Когда срок достигнут и в группе есть живые, партия переходит в
              эпилог — после него можно продолжить игру в бесконечном режиме{' '}
              <strong>песочницы</strong>.
            </li>
          </ul>
        </section>

        <section className="card p-6 space-y-3">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Users className="h-5 w-5" />
            Отряды и секретные действия
          </h2>
          <ul className="space-y-2 text-sm sm:text-base text-slate-200 list-disc pl-5 leading-relaxed">
            <li>
              В каждом ходе игрок действует <strong>Соло</strong> (свой d100) или создаёт/вступает в{' '}
              <strong>Отряд</strong> (1 общий бросок d100 по состоянию создателя отряда).
            </li>
            <li>
              <strong>Бонус отряда:</strong>{' '}
              <span className="font-mono text-emerald-300">+3</span> за каждого участника сверх
              создателя (без искусственного потолка +10; общая сумма всех модификаторов зажата в
              диапазоне −40…+40).
            </li>
            <li>
              <strong>Секрет в отряде:</strong> каждый участник отряда (включая создателя),
              указавший тайное действие, даёт{' '}
              <span className="font-mono text-rose-300">−3</span> к общему броску отряда и получает
              отдельный приватный бросок d100.
            </li>
            <li>
              <strong>Секрет в соло:</strong> даёт{' '}
              <span className="font-mono text-rose-300">−10</span> к основному броску игрока и
              отдельный приватный бросок d100.
            </li>
            <li>
              На общем экране ТВ показывается только <strong>итоговое число</strong> без натурального
              броска и раскладки модификаторов — штрафы за тайные действия не раскрываются. Когда
              все активные не-AFK игроки подтвердят ход, запускается <strong>5-секундный отсчёт</strong>{' '}
              (можно успеть отменить готовность на телефоне).
            </li>
            <li>
              Создатель отряда может изменить цель отряда (сбрасывает готовность участников) или
              исключить участника в соло.
            </li>
          </ul>
        </section>

        <section className="card p-6 space-y-4">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Dices className="h-5 w-5" />
            Шкала броска d100
          </h2>
          <p className="text-sm text-mist">
            Модификаторы: помощь отряда (+3 за участника сверх создателя), тяжёлая травма (−15),
            стресс ≥ 70 (−10), секретное действие (−3 за каждого в отряде / −10 соло). Сумма
            модификаторов ограничена −40…+40.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 text-sm">
            <div className="panel p-3 border-rose-500/50">
              <div className="font-mono font-bold text-rose-300">Натуральные 1–2</div>
              <div className="text-slate-200">Критический провал (всегда ровно 2%)</div>
            </div>
            <div className="panel p-3">
              <div className="font-mono font-bold text-rose-200">Итог 1–25</div>
              <div className="text-slate-200">Провал</div>
            </div>
            <div className="panel p-3">
              <div className="font-mono font-bold text-amber-200">Итог 26–45</div>
              <div className="text-slate-200">Провал с плюсом</div>
            </div>
            <div className="panel p-3">
              <div className="font-mono font-bold text-amber-100">Итог 46–70</div>
              <div className="text-slate-200">Успех с ценой</div>
            </div>
            <div className="panel p-3">
              <div className="font-mono font-bold text-emerald-200">Итог 71–100</div>
              <div className="text-slate-200">Чистый успех</div>
            </div>
            <div className="panel p-3 border-amberlamp/60">
              <div className="font-mono font-bold text-amber-200">Натуральные 99–100</div>
              <div className="text-slate-200">Критический успех (всегда ровно 2%)</div>
            </div>
          </div>
        </section>

        <section className="card p-6 space-y-3">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Package className="h-5 w-5" />
            Инвентарь (лимит 6 предметов)
          </h2>
          <p className="text-sm sm:text-base text-slate-200 leading-relaxed">
            Каждый персонаж может нести на руках максимум <strong>6 предметов</strong>. Если лимит
            превышен, новые вещи автоматически остаются в тайнике текущей локации, а игрок получает
            предупреждение в итогах хода. Ресурсы локаций (еда, вода, медикаменты) выводятся на ТВ
            округлённо: <em>Нет / Критично / Мало / Хватает / В избытке</em>.
          </p>
        </section>

        <section className="card p-6 space-y-3">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Sparkles className="h-5 w-5" />
            Прокачка навыков и длинные ходы
          </h2>
          <p className="text-sm sm:text-base text-slate-200 leading-relaxed">
            У каждого человека 6 прикладных навыков (0–3): вождение, медицина, механика,
            электроника, ремесло и выживание. Поднять навык на +1 можно{' '}
            <strong>только на длинных ходах от 1 недели (168 часов) и больше</strong> при наличии
            реальной практики или справочников. На коротких ходах прокачка недоступна.
          </p>
          <p className="text-sm sm:text-base text-slate-200 leading-relaxed">
            <strong>Лечение травм:</strong> со временем таймер травмы уменьшается сам, а успешное
            лечение с аптечкой или уходом ускоряет восстановление либо снимает травму сразу.
          </p>
        </section>

        <section className="card p-6 space-y-3">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <UserX className="h-5 w-5" />
            AFK-игроки
          </h2>
          <p className="text-sm sm:text-base text-slate-200 leading-relaxed">
            Если игрок отошёл, ведущий может отметить его как <strong>AFK</strong>: он не тормозит
            старт хода и для него не кидаются публичный и секретный броски d100. Персонаж остаётся
            на месте, ничего не добывает и подвержен голоду, холоду и угрозам локации на общих
            основаниях.
          </p>
        </section>

        <section className="card p-6 space-y-3">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Zap className="h-5 w-5" />
            6 систем инфраструктуры (Часы распада)
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm text-slate-200">
            <div className="panel p-3">
              <strong>1. Электросеть:</strong> стабильна до 8ч → перебои 8–20ч → отключена с 20ч.
            </div>
            <div className="panel p-3">
              <strong>2. Связь и интернет:</strong> работает до 10ч → деградация 10–26ч → нет с 26ч.
            </div>
            <div className="panel p-3">
              <strong>3. Отопление:</strong> работает до 20ч → остывает 20–32ч → отключено с 32ч.
            </div>
            <div className="panel p-3">
              <strong>4. Водопровод:</strong> напор падает с 20ч → нет с 44ч; в мороз ниже −5°C
              более 48ч без тепла трубы лопаются.
            </div>
            <div className="panel p-3">
              <strong>5. Продукты:</strong> скоропорт портится через 2–5 дней (на морозе медленнее),
              через 180 дней остаются только консервы.
            </div>
            <div className="panel p-3">
              <strong>6. Топливо:</strong> бензин деградирует со 120 дней; дизель густеет при
              −30°C и ниже; газ хуже испаряется ниже −5°C.
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}

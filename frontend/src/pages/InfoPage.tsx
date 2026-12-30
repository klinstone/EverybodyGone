import { Dices, Dog, Shield, Sparkles, Users, Zap } from 'lucide-react';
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
              <strong>Канон по АЭС:</strong> современные реакторы глушатся автоматикой при потере
              персонала и сети; мгновенного «Чернобыля» в первые дни не происходит.
            </li>
            <li>
              Игра начинается на отметке <strong>4 часа</strong> после исчезновения со стартовым
              стрессом <span className="font-mono text-amber-200">35</span> у всех людей.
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
              <strong>Отряд</strong> (1 общий бросок d100 по состоянию лидера + бонус помощи{' '}
              <span className="font-mono text-emerald-300">+5</span> за каждого помощника, максимум{' '}
              <span className="font-mono text-emerald-300">+10</span>).
            </li>
            <li>
              В сворачиваемом поле <strong>«Секретное действие»</strong> можно тайно задумать свой
              шаг. Это даёт <span className="font-mono text-rose-300">−10</span> к основному броску
              и отдельный приватный бросок d100 — виден только на вашем телефоне.
            </li>
            <li>
              На общем экране ТВ ресурсы локаций выводятся округлённо (<em>В избытке / Хватает /
              Мало / Критично / Нет</em>), чтобы мелкая тайная кража не выдавалась точным числом.
            </li>
            <li>
              Все тайны партии хранятся скрыто и раскрываются только в финале по кнопке{' '}
              <strong>«Показать все тайны»</strong>.
            </li>
          </ul>
        </section>

        <section className="card p-6 space-y-4">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Dices className="h-5 w-5" />
            Шкала броска d100
          </h2>
          <p className="text-sm text-mist">
            Модификаторы: режим (+15 лёгкий / 0 реализм / −15 хардкор), помощь (+5/+10), тяжёлая
            травма (−15), стресс ≥ 70 (−10), секретное действие (−10), чутьё собаки (+10). Общая
            сумма ограничена диапазоном −40…+40.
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
            <Sparkles className="h-5 w-5" />
            Прокачка навыков и длинные ходы
          </h2>
          <p className="text-sm sm:text-base text-slate-200 leading-relaxed">
            У каждого человека 6 прикладных навыков (0–3): вождение, медицина, механика,
            электроника, ремесло и выживание. Поднять навык на +1 можно{' '}
            <strong>только на длинных ходах от 1 недели (168 часов) и больше</strong> при наличии
            реальной практики или справочников. На коротких ходах прокачка жёстко блокируется
            сервером.
          </p>
        </section>

        <section className="card p-6 space-y-3">
          <h2 className="text-xl font-semibold text-amber-200 flex items-center gap-2">
            <Dog className="h-5 w-5" />
            Режим Собаки и «Чутьё»
          </h2>
          <ul className="space-y-2 text-sm sm:text-base text-slate-200 list-disc pl-5 leading-relaxed">
            <li>
              На следующем ходу после гибели персонажа к группе прибивается брошенная собака —
              игрок задаёт ей кличку и описание.
            </li>
            <li>
              Собака <strong>не кидает кубик</strong>, не получает травм и{' '}
              <strong>не может умереть</strong>. Действует строго как животное (нюх, разведка,
              охрана, отвлечение — без машин, книг и техники).
            </li>
            <li>
              Каждый ход собака выбирает одно из двух: получить на свой телефон скрытую подсказку о
              ближайшем риске, ИЛИ дать <span className="font-mono text-emerald-300">+10</span>{' '}
              одному живому игроку в той же локации (бонусы от нескольких собак не складываются).
            </li>
            <li>Если погибли все игроки-люди, партия сразу переходит в эпилог.</li>
          </ul>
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
              −10°C; газ хуже испаряется ниже −5°C.
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}

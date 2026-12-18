"use strict";
const $ = (s) => document.querySelector(s);
const esc = (x) => String(x ?? "—").replace(/[<>&"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const time = (t) => new Date(t * 1000).toISOString().slice(11, 19) + " UTC";
const key = location.hash.slice(1) || sessionStorage.getItem("access");
history.replaceState(null, "", "/");
if (key) sessionStorage.setItem("access", key);
const headers = { Authorization: "Bearer " + key, "Content-Type": "application/json" };
const pages = {
  home: "Обзор",
  perf: "Эффективность",
  network: "Сеть и пиры",
  vdp: "Программа VDP",
  history: "История RPC",
  doctor: "Monad Doctor",
  security: "Безопасность",
  install: "Установка",
  upgrade: "Обновление",
  recovery: "Восстановление",
  journal: "Журнал",
};
const paths = {
  history: "M3 7q0-4 9-4t9 4v10q0 4-9 4t-9-4z M3 7q0 4 9 4t9-4M3 12q0 4 9 4t9-4",
  home: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  perf: "M2 12h5l3-8 4 16 3-8h5",
  network:
    "M9 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0 M2 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0 M16 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0 M10 8 6 15m8-7 4 7M8 18h8",
  vdp: "M12 2 21 6v6q0 6-9 10-9-4-9-10V6z M8.5 12l2.5 2.5 5-5",
  doctor: "M4 3H2v5a6 6 0 0 0 12 0V3h-2 M8 14v1a6 6 0 0 0 12 0v-2 M18 11a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  security: "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
  upgrade: "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
  recovery: "M3 12a9 9 0 1 1 3 6 M3 5v7h7 M12 7v5l3 2",
  install: "M3 7 12 2l9 5v10l-9 5-9-5z M3 7l9 5 9-5M12 12v10M8 4l9 5",
  next: "m9 6 6 6-6 6",
  jump: "M5 19 19 5 M7 5h12v12",
  down: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  time: "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M12 7v5l3 2",
  stack: "m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
  menu: "M3 6h18M3 12h18M3 18h18",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
  vote: "M12 3a9 9 0 1 0 9 9 M8 11l4 4L21 5",
  rpc: "M3 4h18v6H3z M3 14h18v6H3z M6 7h1m-1 10h1",
};
const glyph = { ...paths, journal: paths.time };
const verbs = {
  plan: "Пробный запуск",
  install: "Установить",
  check: "Проверить релиз",
  apply: "Установить обновление",
  rollback: "Откатить версии",
  diagnose: "Диагностика",
  backup: "Создать копию",
  restore: "Восстановить",
  verify: "Проверить копию",
};
const past = {
  plan: "Пробный запуск",
  install: "Установка Full Node",
  check: "Проверка MF-22",
  apply: "Обновление пакетов",
  rollback: "Откат пакетов",
  backup: "Копия TrieDB и node.toml",
  restore: "Восстановление из копии",
  verify: "Проверка архива",
  diagnose: "Диагностика",
};
const warnings = {
  install:
    "Будет размечен пустой виртуальный диск и установлена исходная пара пакетов. В лаборатории допускается пропуск требований к физическому серверу.",
  apply: "Будут сохранены прежние пакеты и конфигурация. Службы останутся остановлены.",
  rollback: "Будут возвращены предыдущие версии обоих пакетов. После активации откат заблокирован.",
  backup: "Будет создан локальный снимок раздела TrieDB и конфигурации. Ключи не копируются.",
  restore:
    "Данные целевого раздела и node.toml будут восстановлены из проверенной копии. Изменения после снимка будут потеряны.",
};
let home = "",
  db = "",
  stale = false;
let page = "home",
  d,
  busy = false,
  revision = -1,
  chosen,
  net = "testnet",
  role = "full",
  stamp;
const icon = (id) =>
  '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="' +
  glyph[id] +
  '"/></svg>';
const btn = (a, primary = false, enabled = true) =>
  '<button id="' +
  a +
  '" ' +
  (primary ? 'class="primary" ' : "") +
  (enabled && !busy && !stale && (!d.pending || [d.pending, "verify", "diagnose"].includes(a))
    ? ""
    : "disabled") +
  ">" +
  verbs[a] +
  "</button>";
const badge = (text, kind = "") => '<span class="badge ' + kind + '">' + esc(text) + "</span>";
const row = (k, v) => '<div class="row"><span>' + k + "</span><strong>" + v + "</strong></div>";
const box = (title, body) => "<article><h2>" + title + "</h2>" + body + "</article>";
const group = (a, b) => '<div class="grid">' + a + b + "</div>";
const actions = (...a) => '<div class="actions">' + a.join("") + "</div>";
const go = (to, label) => '<button class="jump" data-go="' + to + '">' + label + " →</button>";
const pair = (x) => esc(x?.monad) + " / " + esc(x?.["monad-services"]);
const pick = (id, label, options, value) =>
  "<label>" +
  label +
  '<select id="' +
  id +
  '" ' +
  (busy || d.part ? "disabled" : "") +
  ">" +
  Object.entries(options)
    .map(
      ([k, v]) => '<option value="' + k + '" ' + (k === value ? "selected" : "") + ">" + v + "</option>",
    )
    .join("") +
  "</select></label>";
function installation() {
  const partial = d.resume === true;
  const p = d.plan,
    locked = d.part || !!d.serial;
  const physical = d.options ?? [{ name: d.dev, size: d.gib, serial: d.serial, free: !d.part }];
  if (locked) {
    home = d.home || "system";
    db = d.serial;
  } else if (!home && !db && p?.layout) {
    home = p.layout.home;
    db = p.layout.db;
  }
  const label = (x) => x.serial + " · " + x.size + " ГиБ · " + x.name;
  const homeChoices = { "": "Выберите диск", system: "Системный раздел · без разметки" };
  const dbChoices = { "": "Выберите диск TrieDB" };
  for (const opt of physical) {
    if ((opt.free && opt.serial !== db) || opt.serial === home) homeChoices[opt.serial] = label(opt);
    if (
      (opt.free && opt.serial !== home && opt.size >= 64 && (opt.sector ?? 512) === 512) ||
      opt.serial === db
    )
      dbChoices[opt.serial] = label(opt);
  }
  const complete = !!(home && db && db !== home && homeChoices[home] && dbChoices[db]);
  const ok =
      p &&
      p.net === net &&
      p.role === role &&
      !d.part &&
      p.layout?.home === home &&
      p.layout?.db === db &&
      complete,
    ready = ((ok && !d.pending) || partial) && net === "testnet" && role === "full";
  verbs.install = partial ? "Завершить установку" : "Установить";
  warnings.install =
    "ВМ подготовит " +
    (home === "system"
      ? "каталог узла на системном разделе без переразметки"
      : "ext4 для /home/monad на " + home) +
    " и раздел TrieDB на " +
    db +
    ". Выбранные пустые NVMe будут размечены. Запуск служб отключён.";
  if (partial)
    warnings.install =
      "Повторно проверить существующую TrieDB и завершить настройку. Разметка и форматирование выключены.";
  return (
    group(
      box(
        "Профиль установки",
        '<div class="fields">' +
          pick("net", "Сеть", { testnet: "Testnet", mainnet: "Mainnet" }, net) +
          pick("role", "Роль", { full: "Full Node", validator: "Validator" }, role) +
          "</div>" +
          row(
            "Пакеты " + (d.part ? "на диске" : "для теста"),
            d.part ? pair(d.installed) : "0.17.0 / 0.1.0",
          ) +
          row("Системный раздел", d.free + " ГиБ свободно") +
          row("Виртуальная машина", d.cpu + " vCPU · " + d.ram + " ГиБ") +
          row("Запуск служб", "Отключён") +
          "<p>Только Testnet Full Node. Для других профилей доступен пробный запуск. Ключи не создаются.</p>",
      ),
      box(
        "Размещение данных",
        pick("home", "Каталог узла · /home/monad", homeChoices, home) +
          pick("db", "База данных · TrieDB", dbChoices, db) +
          "<p>Пакеты APT остаются в Ubuntu. Для базы нужен отдельный NVMe. Диски с данными и контрольный диск исключены.</p>",
      ),
    ) +
    box(
      "Подготовка и проверка",
      row(
        "Monad Doctor",
        p ? esc(p.checks) + " проверок · " + esc(p.fails) + " не пройдено" : "Ожидает проверки",
      ) +
        row("Пробный запуск", ok || (d.part && p) ? badge("Пройден", "good") : "Требуется") +
        row(
          "Состояние",
          d.pending !== "install" &&
            d.part &&
            d.config &&
            d.history.some((h) => h.action === "install" && h.ok)
            ? badge("Установлено", "good")
            : d.part
              ? badge("Проверить установку", "warn")
              : "До установки",
        ) +
        (p?.codes?.length ? "<p>" + esc(p.codes.join(" · ")) + "</p>" : "") +
        "<p>На стенде разрешены виртуализация и ограниченные ресурсы. Сетевая синхронизация отключена.</p>" +
        actions(
          btn("plan", !ready && !d.part, !d.part && complete),
          btn("install", ready, ready),
          d.part ? go("upgrade", "К обновлению") : "",
        ),
    )
  );
}
function upgrade() {
  const r = d.release,
    c = d.change;
  const same = r && Object.keys(r.versions).every((k) => d.installed[k] === r.versions[k]);
  return (
    group(
      box(
        "Версии пакетов",
        '<div class="versions"><span>Пакет</span><span>Сейчас</span><span>Цель MF</span>' +
          ["monad", "monad-services"]
            .map(
              (k) =>
                "<b>" +
                k +
                "</b><strong>" +
                esc(d.installed[k]) +
                '</strong><strong class="mint">' +
                esc(r?.versions[k]) +
                "</strong>",
            )
            .join("") +
          "</div>" +
          "<p>Оба пакета обновляются вместе. До запуска служб можно вернуть предыдущие версии.</p>",
      ),
      box(
        "Подлинность релиза",
        row("Анонс", "MF-22 · Testnet") +
          row("Подписи GPG", r ? badge(r.signers.length + " проверены", "good") : "Ожидают проверки") +
          row("Подписанты", r ? esc(r.signers.join(" · ")) : "—") +
          row("Проверено", r ? time(r.at) : "—"),
      ),
    ) +
    box(
      "Управление обновлением",
      row(
        "Предварительная проверка",
        r
          ? r.blockers.length
            ? badge("Есть замечания", "warn")
            : badge("Пройдена", "good")
          : "Требуется",
      ) +
        (r?.blockers || []).map((x) => "<p>" + esc(x) + "</p>").join("") +
        row(
          "Операция",
          c?.phase === "rolled_back"
            ? "Выполнен откат"
            : same
              ? "Целевые версии установлены"
              : "До обновления",
        ) +
        row("Резервная копия", c ? esc(c.run_id) : "Создаётся перед заменой") +
        "<p>Сетевые службы заблокированы в ВМ. После обновления пакеты остаются без активации.</p>" +
        actions(
          btn("check", !r, !!d.part),
          btn("apply", true, !!r && !same && !r.blockers.length),
          btn("rollback", false, same && c?.phase === "pending"),
          same ? go("recovery", "К восстановлению") : "",
        ),
    )
  );
}
function recovery() {
  verbs.restore = d.pending === "restore" ? "Продолжить восстановление" : "Восстановить";
  const im = d.image,
    g = d.pending === "restore" ? null : d.diagnosis;
  return (
    group(
      box(
        "Службы ВМ",
        Object.entries(d.units)
          .map(([k, v]) => row(esc(k), badge(v === "inactive" ? "Остановлена" : v)))
          .join("") +
          "<p>Консенсус отключён. " +
          (g?.local != null ? "Блок " + esc(g.local) : "Нет локального RPC для сравнения высот.") +
          "</p>",
      ),
      box(
        "Диагностика",
        row("Раздел TrieDB", d.part ? "Подключён" : "Нет") +
          row("Файл node.toml", d.config ? "На диске" : "Отсутствует") +
          row(
            "Проверка базы и настроек",
            g ? badge(g.ok ? "Пройдена" : "Ошибка", g.ok ? "good" : "warn") : "Не запускалась",
          ) +
          actions(btn("diagnose", !im)),
      ),
    ) +
    box(
      "Локальная копия",
      row("Состав", "Раздел TrieDB + node.toml") +
        (d.pending !== "restore" && d.restored
          ? row(
              "Последнее восстановление",
              badge("Сверено · " + d.restored.count + " бл. по 4 МиБ", "good"),
            )
          : "") +
        (im
          ? row("Образ", esc(im.serial) + " · " + time(im.at)) +
            row(
              "SHA-256 раздела",
              '<code title="' +
                esc(im.sha) +
                '">' +
                esc(im.sha.slice(0, 16)) +
                "…" +
                esc(im.sha.slice(-12)) +
                "</code>",
            )
          : "") +
        "<p>Перед записью проверяются контрольные суммы, идентификатор раздела и версии пакетов. Службы не запускаются.</p>" +
        actions(
          btn("backup", !im, !!d.part && !im && d.installed.monad === "0.17.1"),
          btn("verify", false, !!im),
          btn("restore", true, !!im),
        ),
    )
  );
}
let readOnly = false;
const reports = [],
  groups = { home: "Мониторинг", doctor: "Диагностика", install: "Обслуживание", journal: "События" };
let source = 0,
  period = 6,
  filter = "ALL",
  plot = null;
const report = () => reports[source - 1];
const dateTime = (t) =>
  new Date(t * 1000).toLocaleString("ru-RU", {
    timeZone: "UTC",
    dateStyle: "short",
    timeStyle: "short",
  }) + " UTC";
const labName = () => "ВМ " + (d?.lab || d?.serial?.match(/[0-9]{4}$/)?.[0] || "KVM") + " · Лаборатория";
function labView(logs) {
  const list = box(
    page === "journal" ? "Операции на ВМ" : "Последние операции",
    logs || "<p>Операций пока нет.</p>",
  );
  if (page === "journal") return list;
  if (["install", "upgrade", "recovery"].includes(page))
    return { install: installation, upgrade, recovery }[page]() + list;
  const machine = box(
    "Конфигурация",
    row("Профиль", "Testnet · Full Node") +
      row("Процессор и память", d.cpu + " vCPU · " + d.ram + " ГиБ") +
      row("Свободно в системе", d.free + " ГиБ") +
      row("Пакеты", pair(d.installed)) +
      actions(go("upgrade", "Версии и обновления")),
  );
  const services = box(
    "Службы в изоляции",
    Object.entries(d.units)
      .map(([k, v]) => row(esc(k), badge(v === "inactive" ? "Остановлена" : v)))
      .join("") + "<p>Синхронизация и участие в консенсусе на стенде отключены.</p>",
  );
  const disks = box(
    "Диски",
    d.options
      .map((x) =>
        row(
          esc(x.serial),
          esc(x.size) +
            " ГиБ · " +
            (x.serial === d.serial
              ? "TrieDB"
              : x.serial === d.home
                ? "/home/monad"
                : x.free
                  ? "свободен"
                  : "занят"),
        ),
      )
      .join("") + actions(go("install", "Размещение данных")),
  );
  if (page === "home") return group(machine, services) + disks + list;
  if (page === "doctor")
    return (
      group(
        box(
          "Предварительная диагностика",
          row("Проверки", esc(d.plan?.checks)) +
            row("Не пройдено", esc(d.plan?.fails)) +
            "<p>" +
            esc(d.plan?.codes?.join(" · ") || "Выполните пробный запуск в разделе установки.") +
            "</p>" +
            actions(go("install", "Профиль установки")),
        ),
        machine,
      ) + links()
    );
  if (page === "security")
    return (
      group(
        services,
        box(
          "Защита стенда",
          row("Конфигурация", d.config ? "На диске" : "Нет файла") +
            row("Профиль", "Без ключей валидатора") +
            row("Запуск служб", "Заблокирован") +
            row("Доступ", "Локальный сеанс · SSH"),
        ),
      ) + links()
    );
  return services + links();
}
function links() {
  return box(
    "Выберите снимок для анализа",
    "<p>" +
      ({
        history: "История запросов доступна в снимке Full Node.",
        vdp: "Данные VDP доступны в снимке валидатора.",
      }[page] || "Загрузите JSON со снимком узла. Данные обрабатываются только в этом окне.") +
      "</p>" +
      actions(
        ...reports.map((r, i) =>
          (page === "history" && !r.node_only) || (page === "vdp" && r.node_only)
            ? ""
            : '<button data-source="' + (i + 1) + '">' + esc(r.name) + " →</button>",
        ),
        '<button id="importData">Открыть JSON</button>',
      ),
  );
}
function draw() {
  $("nav").innerHTML = Object.keys(pages)
    .map(
      (k) =>
        (groups[k] ? '<p class="tag">' + groups[k] + "</p>" : "") +
        '<button data-go="' +
        k +
        '" ' +
        (k === page ? 'aria-current="page"' : "") +
        ">" +
        icon(k) +
        pages[k] +
        "</button>",
    )
    .join("");
  plot = null;
  const x = report();
  $("#source").innerHTML = [
    readOnly ? "Снимки узлов" : labName(),
    ...reports.map((y) => y.name + (y.id ? " #" + y.id : "")),
  ]
    .map((l, i) => '<option value="' + i + '">' + esc(l) + "</option>")
    .join("");
  $("#source").value = source;
  $("#sync").disabled = !x && busy;
  $("#sync").textContent = x ? "Скачать JSON" : "Обновить данные";
  $("#network").textContent = x?.network === "mainnet" ? "Mainnet" : "Testnet";
  $("#time").textContent = x ? dateTime(x.ts) : stamp ? time(stamp) : "";
  $("#mode").innerHTML = x
    ? "<b>Только чтение</b><br>Локальный снимок<br>" + dateTime(x.ts)
    : "<b>Изолированная ВМ</b><br>QEMU · KVM<br>Доступ через SSH";
  if (readOnly && !x) {
    $("#mode").innerHTML = "<b>Только чтение</b><br>Локальные снимки";
    $("#network").textContent = "Локально";
  }
  $("#sync").hidden = readOnly && !x;
  $("#notice").hidden = !!x;
  const title =
    '<div class="title"><h1>' +
    pages[page] +
    "</h1>" +
    badge(x ? "Снимок · Только чтение" : readOnly ? "Только чтение" : "KVM · Лаборатория", "violet") +
    "</div>";
  const body = $("#content");
  if (x) {
    body.innerHTML = title;
    if ((page === "history" && !x.node_only) || (page === "vdp" && x.node_only))
      body.insertAdjacentHTML("beforeend", links());
    else if (page !== "journal") {
      const view = monitor(x, page, period, filter);
      body.insertAdjacentHTML("beforeend", '<div class="report">' + view.html + "</div>");
      plot = view.plot;
      plot();
    }
    if (["journal", "install", "upgrade", "recovery"].includes(page))
      body.insertAdjacentHTML(
        "beforeend",
        box(
          "Только чтение",
          "<p>Журнал и операции доступны отдельно на изолированной ВМ. Настройки из снимка не переносятся.</p>" +
            (readOnly ? "" : actions('<button data-source="0">Перейти на ВМ</button>')),
        ),
      );
    return;
  }
  if (readOnly) {
    body.innerHTML =
      title +
      box(
        "Снимки узлов",
        "<p>Откройте один или несколько файлов JSON из gui/snapshot.py. Данные остаются в браузере. Операции на ВМ доступны при запуске с адаптером лаборатории.</p>" +
          actions('<button id="importData" class="primary">Выбрать снимки</button>'),
      );
    return;
  }
  if (!d) {
    body.innerHTML = title + "<p>Ожидание данных лаборатории…</p>";
    return;
  }
  const logs = d.history
    .slice(0, page === "journal" ? 40 : 5)
    .map(
      (h) =>
        '<div class="log"><time>' +
        (page === "journal" ? dateTime(h.at) : time(h.at)) +
        "</time><b>" +
        esc(past[h.action]) +
        "</b><span>" +
        (h.seconds == null ? "—" : esc(h.seconds) + " с") +
        "</span>" +
        badge(h.interrupted ? "Прервано" : h.ok ? "Успешно" : "Отклонено", h.ok ? "good" : "warn") +
        "</div>",
    )
    .join("");
  const target = d.pending === "install" ? "install" : "recovery";
  const interrupted = d.pending === "restore" ? "Восстановление прервано" : "Установка прервана";
  const info =
    d.pending === "restore"
      ? "Перед продолжением образ будет проверен заново. Запишутся только отличающиеся блоки."
      : d.resume
        ? "Раздел TrieDB найден. Установку можно продолжить после проверки базы, без повторной разметки."
        : "Требуется ручная проверка дисков. Повторная разметка отключена.";
  body.innerHTML =
    title +
    (d.pending && !busy
      ? '<div class="incident"><b>' +
        interrupted +
        "</b><div>" +
        info +
        "</div>" +
        (page !== target ? go(target, "К операции") : "") +
        "</div>"
      : "") +
    labView(logs);
}
window.addEventListener("resize", () => plot?.());
async function poll() {
  const res = await fetch("/api", { headers });
  if (!res.ok) throw Error();
  const j = await res.json();
  readOnly = j.readOnly === true;
  if (j.revision !== revision || busy !== j.busy) {
    stale = !!j.error;
    d = j.state;
    stamp = j.updated;
    revision = j.revision;
    busy = j.busy;
    draw();
  }
  $("#notice").textContent = j.busy ? j.progress + "…" : j.error;
  $("#notice").className = j.busy ? "pending" : "error";
  if (j.error && !j.busy && !source) {
    for (const b of document.querySelectorAll("#content button")) b.disabled = true;
  }
  if (j.busy) setTimeout(() => poll().catch(failed), 650);
}
function failed() {
  busy = true;
  draw();
  $("#notice").textContent =
    "Связь с панелью прервалась. Повторно откройте ссылку сеанса и проверьте журнал.";
}
async function start(action, confirm) {
  if (readOnly || busy || (source && action !== "inspect")) return;
  busy = true;
  draw();
  const request = ["plan", "install"].includes(action)
    ? { action, net, role, home, db, confirm }
    : { action, confirm };
  const res = await fetch("/api", { method: "POST", headers, body: JSON.stringify(request) });
  if (!res.ok && res.status !== 409) throw Error();
  await poll();
}
document.onchange = (e) => {
  if (e.target.id === "files") return importFiles(e.target);
  if (e.target.id === "source") {
    source = Number(e.target.value);
    filter = "ALL";
  }
  if (e.target.id === "home") home = e.target.value;
  if (e.target.id === "db") db = e.target.value;
  if (e.target.id === "role") role = e.target.value;
  if (e.target.id === "net") net = e.target.value;
  draw();
};
document.onclick = (e) => {
  const b = e.target.closest("button");
  if (!b || b.disabled) return;
  const a = b.id;
  if (a === "toggle") {
    b.setAttribute("aria-expanded", document.body.classList.toggle("open"));
    return;
  }
  if (a === "load" || a === "importData") return $("#files").click();
  if (a === "sync" && source) return download();
  if (b.dataset.source !== undefined) {
    source = Number(b.dataset.source);
    filter = "ALL";
    draw();
    scrollTo(0, 0);
    return;
  }
  if (b.dataset.period) {
    period = Number(b.dataset.period);
    draw();
    return;
  }
  if (b.dataset.filter) {
    filter = b.dataset.filter;
    draw();
    return;
  }
  if (b.dataset.go) {
    document.body.classList.remove("open");
    $("#toggle").setAttribute("aria-expanded", "false");
    page = b.dataset.go;
    draw();
    scrollTo(0, 0);
    return;
  }
  if (a === "sync") return start("inspect").catch(failed);
  if (a === "cancel" || a === "accept") {
    $("dialog").close();
    if (a === "accept") start(chosen, $("#phrase").value).catch(failed);
    return;
  }
  if (source || !verbs[a]) return;
  if (!warnings[a]) return start(a).catch(failed);
  chosen = a;
  $("#title").textContent = verbs[a];
  $("#warning").textContent = warnings[a];
  $("#phraseText").textContent = a.toUpperCase() + " " + (a === "install" ? home + " " + db : d.serial);
  $("#phrase").value = "";
  $("#accept").disabled = true;
  $("dialog").showModal();
  $("#phrase").focus();
};
$("#phrase").oninput = () =>
  ($("#accept").disabled = $("#phrase").value !== $("#phraseText").textContent);
poll()
  .then(() => {
    if (!readOnly && !busy && (!d || ($("#notice").className === "error" && $("#notice").textContent)))
      return start("inspect");
  })
  .catch(failed);

function monitor(d, page, period, filter) {
  const q = d.performance,
    n = d.net,
    v = d.vdp || {},
    r = d.recovery,
    u = d.upgrade,
    sec = d.security;
  const full = d.node_only === true,
    tests = d.history || [];
  const okCount = (k) => tests.filter((a) => a[k] === "ok").length;
  const depth = tests.filter((a) => a.header === "ok" && a.state === "ok").at(-1)?.depth;
  const syncState = () =>
    d.syncing === false && r.reference_minus_local != null && Math.abs(r.reference_minus_local) <= 10
      ? chip("Синхронизирована")
      : d.syncing === true
        ? chip("Синхронизация", "gold")
        : chip("Проверить высоту", "gold");
  const historyBox = () =>
    box(
      "История RPC",
      rows([
        ["Блоки получены", okCount("header") + " из " + tests.length],
        ["Состояние получено", okCount("state") + " из " + tests.length],
        ["Наибольшая успешная глубина", depth ? fmt(depth) : "—"],
      ]),
      link("history", "Открыть"),
    );
  const testing = (x) =>
    x === "ok"
      ? chip("Доступно")
      : x === "unknown"
        ? chip("Нет ответа", "muted")
        : chip("Нет данных", "gold");
  function historyView() {
    let list = tests
      .map(
        (a) =>
          "<tr><td>" +
          fmt(a.depth) +
          "</td><td>" +
          fmt(a.height) +
          "</td><td>" +
          stamp(a.ts) +
          "</td><td>" +
          testing(a.header) +
          "</td><td>" +
          testing(a.state) +
          "</td></tr>",
      )
      .join("");
    return (
      '<div class="tiles">' +
      box(
        "Чтение блоков",
        '<div class="num">' +
          okCount("header") +
          " <small>из " +
          tests.length +
          "</small></div><small>eth_getBlockByNumber</small>",
      ) +
      box(
        "Историческое состояние",
        '<div class="num">' +
          okCount("state") +
          " <small>из " +
          tests.length +
          "</small></div><small>eth_getBalance</small>",
      ) +
      "</div>" +
      box(
        "Выборка от блока " + fmt(n.height),
        '<table class="probes"><thead><tr><th>Глубина</th><th>Блок</th><th>Время блока</th><th>Блок RPC</th><th>Состояние</th></tr></thead><tbody>' +
          list +
          "</tbody></table>",
      ) +
      note(
        "Глубина указана в блоках от локальной высоты. Для состояния запрошен баланс системного контракта стейкинга на том же блоке. Проверены только перечисленные точки. Полнота архива и точная граница хранения не определялись.",
      )
    );
  }

  const ic = (k, size = 17, cls = "") =>
    '<svg class="' +
    cls +
    '" width="' +
    size +
    '" height="' +
    size +
    '" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="' +
    paths[k] +
    '"/></svg>';
  const esc = (x) => String(x ?? "—").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
  const fmt = (x, m = 3) =>
    !Number.isFinite(x) ? "—" : x.toLocaleString("ru-RU", { maximumFractionDigits: m });
  const clock = (t) => new Date(t * 1000).toISOString().slice(11, 16);
  const stamp = (t) =>
    t
      ? new Date(t * 1000).toLocaleString("ru-RU", {
          timeZone: "UTC",
          dateStyle: "short",
          timeStyle: "short",
        }) + " UTC"
      : "—";
  const statuses = {
    PASS: "Пройдено",
    WARN: "Внимание",
    FAIL: "Ошибки",
    SKIP: "Пропущено",
    INFO: "Сведения",
  };
  const total = (code) => d.doctor.filter((x) => x[2] === code).length;
  const link = (k, txt = "Подробнее") =>
    '<button class="link" data-go="' + k + '">' + txt + ic("next", 14) + "</button>";
  const chip = (txt, cl = "green") =>
    '<span class="chip ' + cl + '"><i class="dot"></i>' + txt + "</span>";
  const bool = (x, yes = "Да", no = "Нет") => (x == null ? "—" : x ? yes : no);
  const rows = (list) =>
    "<div>" +
    list
      .map(
        ([l, val, cl]) =>
          '<div class="line"><span>' +
          l +
          '</span><strong class="' +
          (cl || "") +
          '">' +
          val +
          "</strong></div>",
      )
      .join("") +
    "</div>";
  const box = (title, body, action = "") =>
    '<section class="box"><div class="spread"><h2>' +
    title +
    "</h2>" +
    action +
    "</div>" +
    body +
    "</section>";
  const note = (s) => '<div class="banner">' + s + "</div>";
  const grid = (a, b) => '<div class="tiles">' + a + b + "</div>";
  const service = () =>
    box(
      "Службы ноды",
      rows(
        [
          ["monad-bft", "Консенсус"],
          ["monad-execution", "Исполнение"],
          ["monad-rpc", "RPC"],
        ].map(([key, name]) => [
          name + " <small> · " + key + "</small>",
          r.services?.[key] === "active" ? chip("Работает") : chip(esc(r.services?.[key]), "gold"),
        ]),
      ),
      link("recovery", "Проверка"),
    );
  const act = () =>
    v.consensus == null
      ? chip("Сет неизвестен", "muted")
      : v.consensus
        ? chip("В активном сете")
        : chip("Вне активного сета", "gold");
  const sync = () =>
    v.in_sync == null
      ? chip("Нет данных", "muted")
      : v.in_sync
        ? chip("Синхронизирован")
        : chip("Отставание", "gold");
  const vbox = () =>
    box(
      "Реестр MonadInfra",
      rows([
        [
          "Статус проверок",
          esc(v.compliance?.toUpperCase()),
          v.compliance === "green" ? "green" : "gold",
        ],
        ["Флаг VDP", bool(v.registry_vdp, "Да", "Нет")],
        ["Окно ротации", v.rotation === "in" ? "Внутри" : v.rotation === "out" ? "Вне окна" : "—"],
      ]),
      link("vdp", "Открыть VDP"),
    );
  const card = (key, icon, title, num, sub, cl) =>
    '<button class="box card" data-go="' +
    key +
    '"><span class="row">' +
    ic(icon, 17, cl) +
    " " +
    title +
    ic("jump", 14, "corner") +
    '</span><span class="num">' +
    num +
    "</span><small>" +
    sub +
    "</small></button>";
  const cards = () =>
    '<div class="cards">' +
    card(
      "recovery",
      "stack",
      "Высота блока",
      fmt(r.local_height),
      'Публичный RPC <span class="break">' + fmt(r.reference_height) + "</span>",
      "purple",
    ) +
    (full
      ? card(
          "perf",
          "vote",
          "Фиксации блоков",
          fmt(q.current.commits),
          "За час · ранее " + fmt(q.previous.commits),
          "green",
        )
      : card(
          "perf",
          "vote",
          "Создано голосов",
          fmt(q.current.votes_created),
          fmt(q.current.votes_created_per_100_observed_rounds) +
            ' на 100 раундов <span class="break">за час</span>',
          "green",
        )) +
    card(
      "network",
      "network",
      "Обнаружено пиров",
      fmt(n.gauges.discovered_peers),
      "Сессий WireAuth · " + fmt(n.gauges.live_sessions),
      "INFO",
    ) +
    card(
      "perf",
      "time",
      "Тайм-ауты",
      fmt(q.current.local_timeouts),
      "За час · ранее " + fmt(q.previous.local_timeouts),
      "gold",
    ) +
    "</div>";
  let series = page === "network" ? "peers" : "delay";
  function ring() {
    let offset = 0,
      arcs = "",
      labels = "";
    const count = d.doctor.length;
    for (const [k, l] of Object.entries(statuses)) {
      const x = total(k),
        frac = (x / (count || 1)) * 100;
      if (frac)
        arcs +=
          '<circle class="' +
          k +
          '" stroke="currentColor" cx="70" cy="70" r="59" pathLength="100" stroke-dasharray="' +
          Math.max(frac - 0.66, frac * 0.8) +
          ' 100" stroke-dashoffset="-' +
          offset +
          '"/>';
      offset += frac;
      labels +=
        '<div class="spread"><span class="row"><i class="dot ' +
        k +
        '"></i>' +
        l +
        "</span><b>" +
        (count ? x : "—") +
        "</b></div>";
    }
    return box(
      "Monad Doctor",
      '<div class="ring"><svg viewBox="0 0 140 140" fill="none" stroke-width="12"><g transform="rotate(-90 70 70)">' +
        arcs +
        '</g></svg><div class="center"><b>' +
        (count || "—") +
        '</b><small>проверок</small></div></div><div class="statusgrid">' +
        labels +
        "</div>",
      link("doctor", "Все проверки"),
    );
  }
  function chart() {
    let delay = series === "delay";
    return (
      '<section class="box chartbox"><div class="spread charthead"><h2>' +
      (delay ? (full ? "Задержка BFT" : "Задержка голосования") : "Пиры и сессии") +
      '</h2><div class="tabs">' +
      [1, 6, 24]
        .map(
          (x) =>
            '<button data-period="' +
            x +
            '" aria-pressed="' +
            (x === period) +
            '" class="' +
            (x === period ? "chosen" : "") +
            '">' +
            x +
            " ч</button>",
        )
        .join("") +
      '</div></div><div class="row legend"></div><div class="chart" role="img" aria-label="Временной ряд из Prometheus, UTC" tabindex="0"></div></section>'
    );
  }
  function draw() {
    const el = $(".chart");
    if (!el) return;
    const delay = series === "delay",
      keys = delay ? ["p99", "p50"] : ["peers", "sessions"],
      names = delay ? ["P99", "P50"] : ["Пиры", "Сессии"],
      unit = delay ? " мс" : "";
    const start = d.ts - period * 3600,
      colors = ["#ac8dff", "#61dcb9"];
    const data = keys.map((k) => (d.series[k] || []).filter(([t]) => t >= start && t <= d.ts));
    const vals = data.flatMap((arr) => arr.map((a) => a[1]));
    if (!vals.length) {
      el.textContent = "Нет замеров за этот период";
      return;
    }
    const w = el.clientWidth,
      h = 204,
      left = 33,
      right = w - 8,
      bottom = h - 25,
      top = 9;
    const hi = Math.max(4, Math.ceil(Math.max(...vals) / 40) * 40);
    const x = (t) => left + ((t - start) / (period * 3600)) * (right - left),
      y = (v) => bottom - (v / hi) * (bottom - top);
    const label = (tx, ty, v, alignment) =>
      '<text x="' +
      tx +
      '" y="' +
      ty +
      '" text-anchor="' +
      alignment +
      '" fill="#959ab2" font-size="10.5">' +
      v +
      "</text>";
    let svg = '<svg viewBox="0 0 ' + w + " " + h + '">';
    for (let i = 0; i <= 4; i++) {
      const v = (hi * i) / 4;
      svg +=
        '<path d="M' +
        left +
        " " +
        y(v) +
        "H" +
        right +
        '" stroke="#303140" stroke-dasharray="3 4"/>' +
        label(left - 9, y(v) + 3, v, "end");
    }
    const steps = w < 460 ? 3 : 6;
    for (let i = 0; i <= steps; i++) {
      const t = start + (period * 3600 * i) / steps;
      svg += label(x(t), h - 3, clock(t), i === 0 ? "start" : i === steps ? "end" : "middle");
    }
    $(".legend").innerHTML = names
      .map(
        (k, i) =>
          '<div class="row"><i class="dot curve' +
          i +
          '"></i>' +
          k +
          " <b>" +
          fmt(data[i].at(-1)?.[1]) +
          unit +
          "</b></div>",
      )
      .join("");
    data.forEach((arr, i) => {
      svg +=
        '<defs><linearGradient id="fade' +
        i +
        '" x2="0" y2="1"><stop stop-color="' +
        colors[i] +
        '" stop-opacity=".19"/><stop offset="1" stop-color="' +
        colors[i] +
        '" stop-opacity="0"/></linearGradient></defs>';
      const groups = [];
      for (const p of arr) {
        if (!groups.length || p[0] - groups.at(-1).at(-1)[0] > 90) groups.push([]);
        groups.at(-1).push(p);
      }
      for (const pts of groups) {
        const path = "M" + pts.map(([t, v]) => x(t).toFixed(1) + " " + y(v).toFixed(1)).join(" L");
        svg +=
          '<path fill="url(#fade' + i + ')" d="' + path + "V" + bottom + "H" + x(pts[0][0]) + 'Z"/>';
        svg +=
          '<path d="' +
          path +
          '" fill="none" stroke="' +
          colors[i] +
          '" stroke-linecap="round" stroke-linejoin="round" stroke-width="' +
          (period === 24 ? 1.1 : 1.65) +
          '"/>';
        const [t, v] = pts.at(-1);
        svg += '<circle cx="' + x(t) + '" cy="' + y(v) + '" r="3" fill="' + colors[i] + '"/>';
      }
    });
    el.innerHTML =
      svg +
      '<path id="hoverline" stroke="#a8a6bc" stroke-dasharray="3 3"/></svg><div hidden class="tip"></div>';
    const tooltip = $(".tip"),
      cursor = $("#hoverline");
    let index = Math.max(...data.map((a) => a.length)) - 1;
    const tt = (mouseX) => {
      const a = data[0].length ? data[0] : data[1];
      index = a.reduce(
        (id, point, j) => (Math.abs(x(point[0]) - mouseX) < Math.abs(x(a[id][0]) - mouseX) ? j : id),
        0,
      );
      const t = a[index][0],
        cx = x(t);
      tooltip.innerHTML =
        "<small>" +
        clock(t) +
        " UTC</small>" +
        data
          .map(
            (row, i) =>
              '<div class="spread"><span class="curve' +
              i +
              '">' +
              names[i] +
              "</span><b>" +
              fmt(row.find((v) => v[0] === t)?.[1]) +
              unit +
              "</b></div>",
          )
          .join("");
      tooltip.hidden = false;
      tooltip.style.left =
        Math.max(
          0,
          Math.min(w - tooltip.offsetWidth, cx > w / 2 ? cx - tooltip.offsetWidth - 8 : cx + 8),
        ) + "px";
      cursor.setAttribute("d", "M" + cx + " " + top + "V" + bottom);
    };
    el.onpointermove = (ev) => tt(ev.clientX - el.getBoundingClientRect().left);
    el.onpointerdown = el.onpointermove;
    el.onpointerleave = el.onblur = () => {
      tooltip.hidden = true;
      cursor.setAttribute("d", "");
    };
    el.onkeydown = (e) => {
      if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
        e.preventDefault();
        const a = data[0].length ? data[0] : data[1];
        tt(x(a[Math.max(0, Math.min(a.length - 1, index + (e.key === "ArrowLeft" ? -1 : 1)))][0]));
      }
    };
  }
  function compare(data, names) {
    return box(
      "Сравнение по часам",
      "<table><thead><tr><th>Показатель</th><th>За 1 ч</th><th>Ранее</th></tr></thead><tbody>" +
        Object.entries(names)
          .map(
            ([k, name]) =>
              "<tr><td>" +
              name +
              "</td><td>" +
              fmt(data.current[k]) +
              "</td><td>" +
              fmt(data.previous[k]) +
              "</td></tr>",
          )
          .join("") +
        "</tbody></table>",
    );
  }
  const doctorNames = {
    "monad.authudp": "События WireAuth",
    "ram.swap": "Занятое место в swap",
    "disk.role": "Назначение диска",
    "sysctl.swappiness": "Параметр swappiness",
    ntp: "Синхронизация NTP",
    needrestart: "Автоперезапуск служб",
    "monad.authudp-peers": "Пиры Authenticated UDP",
    "disk.sched": "Планировщик диска",
    "cpu.clock": "Частота CPU",
    "disk.iops": "Тест IOPS",
    "net.firewall": "Сетевой экран",
    "monad.upstream": "Входящие связи валидатора",
    "disk.os-free": "Свободное место",
    "ssh.passwordauth": "Вход по паролю",
    "ssh.rootlogin": "Вход root",
    "ram.total": "Оперативная память",
    hardware: "Оборудование",
    security: "Безопасность",
    monad: "Monad",
    os: "ОС",
  };
  function ntpNote() {
    const nt = d.ntpsec;
    if (!nt || !d.doctor.some((a) => a[1] === "ntp" && a[2] === "FAIL")) return "";
    return (
      '<div class="clocknote"><b>Повторная проверка NTPsec</b><br>Monad Doctor не распознал службу NTPsec. ' +
      (nt.synced ? "Система подтверждает синхронизацию" : "Синхронизация не подтверждена") +
      ". Смещение выбранного источника " +
      fmt(nt.offset, 4) +
      " мс. Ниже сохранены исходные оценки Doctor.</div>"
    );
  }
  function doctor() {
    const statusesAll = { ALL: "Все", ...statuses },
      order = ["FAIL", "WARN", "SKIP", "INFO", "PASS"];
    return (
      ntpNote() +
      '<div class="filters">' +
      Object.entries(statusesAll)
        .map(
          ([key, name]) =>
            '<button class="btn ' +
            (filter === key ? "chosen" : "") +
            '" data-filter="' +
            key +
            '">' +
            name +
            " · " +
            (key === "ALL" ? d.doctor.length : total(key)) +
            "</button>",
        )
        .join("") +
      "</div>" +
      box(
        "Результаты Doctor",
        '<p class="sub">Четыре раздела без теста диска и без root. Проверьте предупреждения SSH отдельно через sshd -T с правами администратора.</p>' +
          rows(
            d.doctor
              .filter((a) => filter === "ALL" || a[2] === filter)
              .sort((a, b) => order.indexOf(a[2]) - order.indexOf(b[2]))
              .map(([section, k, status]) => [
                (doctorNames[k] || esc(k)) + " <small>· " + doctorNames[section] + "</small>",
                statuses[status],
                status,
              ]),
          ).replace("<div></div>", "<p>Нет записей для этого фильтра</p>"),
      )
    );
  }
  function content() {
    const recovery = box(
      "Сравнение высот",
      rows([
        ["Локальный RPC", fmt(r.local_height)],
        ["Публичный RPC", fmt(r.reference_height)],
        ["Публичный минус локальный", fmt(r.reference_minus_local)],
      ]),
    );
    const packages = box(
      "Пакеты узла",
      rows(
        ["monad", "monad-services"].map((k) => [
          k,
          esc(u.installed?.[k]) + " / " + esc(u.recommended?.[k]),
        ]),
      ) + '<div class="read">Установлено / рекомендовано для этой сети</div>',
    );
    if (page === "history") return historyView();
    if (page === "home")
      return (
        cards() +
        '<div class="duo">' +
        chart() +
        ring() +
        "</div>" +
        grid(service(), full ? historyBox() : vbox())
      );
    if (page === "doctor") return doctor();
    if (page === "perf" && full)
      return (
        '<div class="duo">' +
        chart() +
        compare(q, {
          commits: "Фиксации блоков",
          rounds_qc: "Раунды QC",
          rounds_tc: "Раунды TC",
          local_timeouts: "Тайм-ауты",
        }) +
        "</div>" +
        note(
          "Показаны локальные события BFT за час до " +
            clock(q.until) +
            " UTC. Счётчик фиксаций учитывает блоки сети и не показывает, сколько блоков произвёл этот узел.",
        )
      );
    if (page === "perf")
      return (
        '<div class="duo">' +
        chart() +
        compare(q, {
          votes_created: "Создано голосов",
          proposals_created: "Начато предложений",
          rounds_qc: "Раунды QC",
          rounds_tc: "Раунды TC",
          local_timeouts: "Локальные тайм-ауты",
        }) +
        "</div>" +
        note(
          "Число голосов за час до " +
            clock(q.until) +
            " UTC составило " +
            fmt(q.current.votes_created_per_100_observed_rounds) +
            " в пересчёте на 100 наблюдаемых раундов QC и TC. Счётчики снимаются независимо. Это локальный показатель, а не официальный рейтинг валидатора.",
        )
      );
    if (page === "network")
      return (
        '<div class="duo">' +
        chart() +
        compare(n, {
          wireauth_buffer_drops: "Из буфера WireAuth",
          udp_egress_drops: "Исходящие UDP",
          tcp_egress_drops: "Исходящие TCP",
          incompatible_chunks: "Несовместимые чанки",
        }) +
        "</div>" +
        grid(
          box(
            "Подключения",
            rows([
              ["Обнаружено пиров", fmt(n.gauges.discovered_peers)],
              ["Сессии WireAuth", fmt(n.gauges.live_sessions)],
              ["Upstream", fmt(n.gauges.upstream)],
            ]),
          ),
          box(
            "Ошибки UDP с загрузки хоста",
            rows([
              ["Входящие", fmt(n.host_udp_since_boot.InErrors)],
              ["Буфер приёма", fmt(n.host_udp_since_boot.RcvbufErrors)],
              ["Буфер отправки", fmt(n.host_udp_since_boot.SndbufErrors)],
            ]),
          ),
        ) +
        note(
          "В таблице показано число отброшенных сообщений. Потери в буфере WireAuth считаются отдельно от UDP. Прочерк означает, что нет надёжного измерения.",
        )
      );
    if (page === "vdp")
      return (
        grid(
          vbox(),
          box(
            "Валидатор №" + d.id,
            rows([
              ["Активный набор", act()],
              ["Синхронизация", sync()],
              ["Метрики", bool(v.has_metrics, "Поступают")],
              ["Комиссия", v.commission_pct != null ? esc(v.commission_pct) + "%" : "—"],
              ["Рекомендованная версия", esc(v.expected_version)],
            ]),
          ),
        ) +
        note(
          "Публикация MonadInfra за " +
            stamp(v.published_at) +
            ". Статус VDP, результат проверок и участие в консенсусе учитываются раздельно. Сумма делегации фонда из этих полей не определяется.",
        )
      );
    if (page === "security")
      return (
        grid(
          box(
            "Метрики",
            rows([
              ["BFT · 9143", bool(sec.native_9143, "Доступны")],
              ["RPC · 9144", bool(sec.native_9144, "Доступны")],
              ["Сетевой экран", bool(sec.ufw_active, "Активен", "Выключен")],
            ]),
          ),
          box(
            "Конфигурация",
            rows([
              ["Права node.toml", bool(sec.config_permissions)],
              ["Права окружения", bool(sec.environment_permissions)],
              ["Устаревший ключ удалён", bool(sec.removed_key_absent)],
            ]),
          ),
        ) +
        note(
          "Проверки выполнены без root. Прочерк означает отсутствие данных. Доступность локальных метрик не определяет доступ извне.",
        )
      );
    if (page === "upgrade")
      return (
        grid(
          packages,
          box(
            "Проверка обновления",
            rows([
              ["Сеть", esc(d.network)],
              ["Нерешённые проверки", fmt(u.blockers), u.blockers ? "gold" : ""],
              [
                full ? "Источник" : "Версия по MonadInfra",
                full ? "networks.json" : esc(v.expected_version),
              ],
            ]),
          ),
        ) +
        note(
          "Перед изменением пакетов проверьте подписанный анонс и все замечания CLI. В этом отчёте доступна только сверка версий.",
        )
      );
    if (page === "recovery")
      return (
        grid(service(), recovery) +
        note(
          "Высоты получены двумя последовательными запросами. Небольшая разница возможна даже при нормальной синхронизации. Перезапуск, откат и работа со снимками в этом окне отключены.",
        )
      );
    if (page === "install")
      return (
        grid(
          box(
            "Параметры узла",
            rows([
              ["Сеть", esc(d.network)],
              ["Chain ID", q.chain_id],
              ["Версия Monad", esc(u.installed?.monad)],
            ]),
          ),
          box(
            "Порядок подготовки",
            '<p class="note">1. Выберите роль узла и сеть.<br>2. Сверьте диски и требования в Monad Doctor.<br>3. Проверьте план установки в терминале.</p>',
            link("doctor", "Doctor"),
          ),
        ) + note("Этот снимок показывает конфигурацию на момент сбора. Изменить сервер из него нельзя.")
      );
  }

  return { html: content(), plot: draw };
}
function checkReport(x) {
  const obj = (v) => v && typeof v === "object" && !Array.isArray(v);
  const list = (v, f) => Array.isArray(v) && v.length <= 2048 && v.every(f);
  if (
    !obj(x) ||
    typeof x.name !== "string" ||
    !x.name.trim() ||
    x.name.length > 70 ||
    !Number.isSafeInteger(x.ts) ||
    x.ts < 1 ||
    x.ts > 4102444800 ||
    !["testnet", "mainnet"].includes(x.network) ||
    x.performance?.chain_id !== (x.network === "testnet" ? 10143 : 143) ||
    x.net?.chain_id !== x.performance.chain_id ||
    ![
      x.recovery,
      x.upgrade,
      x.security,
      x.series,
      x.performance.current,
      x.performance.previous,
      x.net.current,
      x.net.previous,
      x.net.gauges,
      x.net.host_udp_since_boot,
    ].every(obj) ||
    !Number.isFinite(x.performance.until) ||
    !(x.node_only === true
      ? x.id == null && list(x.history, obj)
      : (x.node_only === false || x.node_only === undefined) &&
        Number.isSafeInteger(x.id) &&
        x.id > 0) ||
    !list(
      x.doctor,
      (t) =>
        Array.isArray(t) &&
        t.length === 3 &&
        ["monad", "os", "hardware", "security"].includes(t[0]) &&
        typeof t[1] === "string" &&
        /^[a-z0-9_.-]{1,64}$/.test(t[1]) &&
        ["FAIL", "PASS", "INFO", "WARN", "SKIP"].includes(t[2]),
    ) ||
    !["p50", "p99", "peers", "sessions"].every((k) =>
      list(
        x.series[k] ?? [],
        (p) =>
          Array.isArray(p) && p.length === 2 && p.every(Number.isFinite) && p[1] >= 0 && p[1] < 1e12,
      ),
    )
  )
    throw Error();
  for (const view of Object.keys(pages)) if (view !== "journal") monitor(x, view, 6, "ALL");
}
async function importFiles(input) {
  try {
    const batch = [];
    if (!input.files.length) return;
    if (input.files.length + reports.length > 12) throw Error();
    for (const file of input.files) {
      if (file.size > 2 * 1024 * 1024) throw Error();
      const x = JSON.parse(await file.text());
      checkReport(x);
      batch.push(x);
    }
    reports.push(...batch);
    source = reports.length;
    page = "home";
    filter = "ALL";
    $("#feedback").textContent = "";
    draw();
  } catch {
    $("#feedback").textContent =
      "Не удалось открыть снимок. Выберите JSON из Monad Tools до 2 МиБ, максимум 12 снимков.";
  } finally {
    input.value = "";
  }
}
function download() {
  const link = document.createElement("a");
  link.download = "monad-" + report().ts + ".json";
  link.href = URL.createObjectURL(new Blob([JSON.stringify(report())], { type: "application/json" }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

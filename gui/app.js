"use strict";
const $ = (s) => document.querySelector(s);
const esc = (x) => String(x ?? "—").replace(/[<>&"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
const languageKey = "monad-tools.language.v1";
let language = "en";
try {
  if (localStorage.getItem(languageKey) === "ru") language = "ru";
} catch {
  // Browser policies can disable storage, including in a sandboxed frame.
}
const tr = (english, russian) => language === "ru" ? russian : english;
let pages, verbs, past, warnings, groups;
function setLabels() {
  pages = {
    home: tr("Overview", "Обзор"),
    perf: tr("Performance", "Эффективность"),
    network: tr("Network & peers", "Сеть и пиры"),
    vdp: tr("VDP program", "Программа VDP"),
    history: tr("RPC history", "История RPC"),
    doctor: "Monad Doctor",
    security: tr("Security", "Безопасность"),
    install: tr("Installation", "Установка"),
    upgrade: tr("Upgrade", "Обновление"),
    recovery: tr("Recovery", "Восстановление"),
    journal: tr("Activity log", "Журнал"),
  };
  verbs = {
    plan: tr("Dry run", "Пробный запуск"),
    install: tr("Install", "Установить"),
    check: tr("Verify release", "Проверить релиз"),
    apply: tr("Install upgrade", "Установить обновление"),
    rollback: tr("Roll back packages", "Откатить версии"),
    diagnose: tr("Diagnostics", "Диагностика"),
    backup: tr("Create backup", "Создать копию"),
    restore: tr("Restore", "Восстановить"),
    verify: tr("Verify backup", "Проверить копию"),
  };
  past = {
    plan: tr("Dry run", "Пробный запуск"),
    install: tr("Full node installation", "Установка Full Node"),
    check: tr("MF-22 verification", "Проверка MF-22"),
    apply: tr("Package upgrade", "Обновление пакетов"),
    rollback: tr("Package rollback", "Откат пакетов"),
    backup: tr("TrieDB and node.toml backup", "Копия TrieDB и node.toml"),
    restore: tr("Restore from backup", "Восстановление из копии"),
    verify: tr("Archive verification", "Проверка архива"),
    diagnose: tr("Diagnostics", "Диагностика"),
  };
  warnings = {
    install:
      tr("The lab will partition an empty virtual disk and install the initial package pair. The lab allows exceptions to bare-metal hardware requirements.", "Будет размечен пустой виртуальный диск и установлена исходная пара пакетов. В лаборатории допускается пропуск требований к физическому серверу."),
    apply: tr("The previous packages and configuration will be saved. Services will remain stopped.", "Будут сохранены прежние пакеты и конфигурация. Службы останутся остановлены."),
    rollback: tr("Both packages will revert to their previous versions. Rollback is unavailable after activation.", "Будут возвращены предыдущие версии обоих пакетов. После активации откат заблокирован."),
    backup: tr("The lab will save a local snapshot of the TrieDB partition and configuration. Keys are excluded.", "Будет создан локальный снимок раздела TrieDB и конфигурации. Ключи не копируются."),
    restore:
      tr("The verified backup will replace the target partition and node.toml. You will lose all changes made after the snapshot.", "Данные целевого раздела и node.toml будут восстановлены из проверенной копии. Изменения после снимка будут потеряны."),
  };
  groups = { home: tr("Monitoring", "Мониторинг"), doctor: tr("Diagnostics", "Диагностика"), install: tr("Maintenance", "Обслуживание"), journal: tr("Events", "События") };
  document.documentElement.lang = language;
  for (const button of document.querySelectorAll("[data-language]"))
    button.setAttribute("aria-pressed", String(button.dataset.language === language));
  $("#languages").setAttribute("aria-label", tr("Language", "Язык"));
  $("#toggle").setAttribute("aria-label", tr("Sections", "Разделы"));
  $("#menuLabel").textContent = tr("Menu", "Разделы");
  $("#sections").setAttribute("aria-label", tr("Sections", "Разделы"));
  $("#source").setAttribute("aria-label", tr("Data source", "Источник данных"));
  document.title = tr("Monad Tools · Local dashboard", "Monad Tools · Панель управления");
  $("#accessTitle").textContent = tr("Private dashboard", "Закрытая панель");
  $("#accessHelp").textContent = tr(
    "Open the full session link from your terminal. For remote access, first connect through a local SSH tunnel.",
    "Откройте полную ссылку из терминала. Для удалённого доступа сначала подключитесь через локальный SSH-туннель."
  );
  $("#accessWarning").textContent = tr(
    "Local access only · Use an SSH tunnel from another computer. Never expose this port or share the session link.",
    "Только локальный доступ · С другого компьютера подключайтесь через SSH-туннель. Не открывайте порт наружу и не передавайте ссылку."
  );
  $("#load").textContent = tr("Open JSON", "Открыть JSON");
  $("#sync").textContent = tr("Refresh data", "Обновить данные");
  $('label[for="phrase"]').textContent = tr("To confirm, type", "Для подтверждения введите");
  $("#cancel").textContent = tr("Cancel", "Отмена");
  $("#accept").textContent = tr("Confirm", "Подтвердить");

}
function useLanguage(next) {
  if ((next !== "en" && next !== "ru") || next === language) return;
  language = next;
  renderTools();
  setLabels();
  if ($("#feedback").textContent) $("#feedback").textContent = tr("Invalid snapshot. Select up to 12 JSON files of up to 2 MiB each.", "Ошибка снимка. Выберите до 12 файлов JSON до 2 МиБ каждый.");
  draw();
}
function chooseLanguage(next) {
  if (next !== "en" && next !== "ru") return;
  try {
    localStorage.setItem(languageKey, next);
  } catch {
    // Continue with the in-memory selection.
  }

  useLanguage(next);
}
setLabels();



const time = (t) => new Date(t * 1000).toISOString().slice(11, 19) + " UTC";
function sessionKey() {
  const fragment = location.hash.slice(1);
  history.replaceState(null, "", "/");
  if (location.protocol !== "http:" || location.hostname !== "127.0.0.1" ||
      !location.port || window.self !== window.top) return null;

  let value = fragment;
  try {
    if (!value) value = sessionStorage.getItem("access");
  } catch {
    // The full session link also works with browser storage disabled.
  }
  return typeof value === "string" && /^[A-Za-z0-9_-]{43}$/.test(value) ? value : null;
}
// Pasting the full link on the locked page can change just the URL fragment.
window.addEventListener("hashchange", () => {
  if ($("main").hidden && location.hash) location.reload();
});
const key = sessionKey();
const headers = { Authorization: "Bearer " + key, "Content-Type": "application/json" };

function setAccess(allowed) {
  $("aside").hidden = !allowed;
  $("main").hidden = !allowed;
  $("#accessGate").hidden = allowed;
  try {
    if (allowed) sessionStorage.setItem("access", key);
    else sessionStorage.removeItem("access");
  } catch {
    // Session storage is optional.
  }
}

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
  const label = (x) => x.serial + " · " + x.size + tr(" GiB · ", " ГиБ · ") + x.name;
  const homeChoices = { "": tr("Select a disk", "Выберите диск"), system: tr("System volume · keep partitions", "Системный раздел · без разметки") };
  const dbChoices = { "": tr("Select a TrieDB disk", "Выберите диск TrieDB") };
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
  verbs.install = partial ? tr("Finish installation", "Завершить установку") : tr("Install", "Установить");
  warnings.install =
    tr("The VM will prepare ", "ВМ подготовит ") +
    (home === "system"
      ? tr("the node directory on the existing system volume", "каталог узла на системном разделе без переразметки")
      : tr("ext4 for /home/monad on ", "ext4 для /home/monad на ") + home) +
    tr(" and a TrieDB partition on ", " и раздел TrieDB на ") +
    db +
    tr(". The selected empty NVMe drives will be partitioned. Service startup is disabled.", ". Выбранные пустые NVMe будут размечены. Запуск служб отключён.");
  if (partial)
    warnings.install =
      tr("Recheck the existing TrieDB and finish setup. Partitioning and formatting are disabled.", "Повторно проверить существующую TrieDB и завершить настройку. Разметка и форматирование выключены.");
  return (
    group(
      box(
        tr("Installation profile", "Профиль установки"),
        '<div class="fields">' +
          pick("net", tr("Network", "Сеть"), { testnet: "Testnet", mainnet: "Mainnet" }, net) +
          pick("role", tr("Role", "Роль"), { full: "Full Node", validator: "Validator" }, role) +
          "</div>" +
          row(
            tr("Packages ", "Пакеты ") + (d.part ? tr("on disk", "на диске") : tr("for testing", "для теста")),
            d.part ? pair(d.installed) : "0.17.0 / 0.1.0",
          ) +
          row(tr("System volume", "Системный раздел"), d.free + tr(" GiB free", " ГиБ свободно")) +
          row(tr("Virtual machine", "Виртуальная машина"), d.cpu + " vCPU · " + d.ram + tr(" GiB", " ГиБ")) +
          row(tr("Service startup", "Запуск служб"), tr("Disabled", "Отключён")) +
          tr("<p>Installation is available for Testnet full nodes only. Other profiles support dry runs. No keys are generated.</p>", "<p>Только Testnet Full Node. Для других профилей доступен пробный запуск. Ключи не создаются.</p>"),
      ),
      box(
        tr("Storage layout", "Размещение данных"),
        pick("home", tr("Node directory · /home/monad", "Каталог узла · /home/monad"), homeChoices, home) +
          pick("db", tr("Database · TrieDB", "База данных · TrieDB"), dbChoices, db) +
          tr("<p>APT packages stay on Ubuntu. TrieDB needs a separate NVMe drive. Disks with data and the control disk are excluded.</p>", "<p>Пакеты APT остаются в Ubuntu. Для базы нужен отдельный NVMe. Диски с данными и контрольный диск исключены.</p>"),
      ),
    ) +
    box(
      tr("Preflight checks", "Подготовка и проверка"),
      row(
        "Monad Doctor",
        p ? esc(p.checks) + tr(" checks · ", " проверок · ") + esc(p.fails) + tr(" failed", " не пройдено") : tr("Awaiting checks", "Ожидает проверки"),
      ) +
        row(tr("Dry run", "Пробный запуск"), ok || (d.part && p) ? badge(tr("Passed", "Пройден"), "good") : tr("Required", "Требуется")) +
        row(
          tr("Status", "Состояние"),
          d.pending !== "install" &&
            d.part &&
            d.config &&
            d.history.some((h) => h.action === "install" && h.ok)
            ? badge(tr("Installed", "Установлено"), "good")
            : d.part
              ? badge(tr("Check installation", "Проверить установку"), "warn")
              : tr("Not installed", "До установки"),
        ) +
        (p?.codes?.length ? "<p>" + esc(p.codes.join(" · ")) + "</p>" : "") +
        tr("<p>The lab allows virtualization and reduced resources. Network sync is disabled.</p>", "<p>На стенде разрешены виртуализация и ограниченные ресурсы. Сетевая синхронизация отключена.</p>") +
        actions(
          btn("plan", !ready && !d.part, !d.part && complete),
          btn("install", ready, ready),
          d.part ? go("upgrade", tr("Continue to upgrade", "К обновлению")) : "",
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
        tr("Package versions", "Версии пакетов"),
        tr("<div class=\"versions\"><span>Package</span><span>Current</span><span>MF target</span>", "<div class=\"versions\"><span>Пакет</span><span>Сейчас</span><span>Цель MF</span>") +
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
          tr("<p>Both packages are upgraded together. You can roll back before starting the services.</p>", "<p>Оба пакета обновляются вместе. До запуска служб можно вернуть предыдущие версии.</p>"),
      ),
      box(
        tr("Release verification", "Подлинность релиза"),
        row(tr("Announcement", "Анонс"), "MF-22 · Testnet") +
          row(tr("GPG signatures", "Подписи GPG"), r ? badge(r.signers.length + tr(" verified", " проверены"), "good") : tr("Pending verification", "Ожидают проверки")) +
          row(tr("Signers", "Подписанты"), r ? esc(r.signers.join(" · ")) : "—") +
          row(tr("Verified", "Проверено"), r ? time(r.at) : "—"),
      ),
    ) +
    box(
      tr("Upgrade controls", "Управление обновлением"),
      row(
        tr("Preflight check", "Предварительная проверка"),
        r
          ? r.blockers.length
            ? badge(tr("Review required", "Есть замечания"), "warn")
            : badge(tr("Passed", "Пройдена"), "good")
          : tr("Required", "Требуется"),
      ) +
        (r?.blockers || []).map((x) => "<p>" + esc(x) + "</p>").join("") +
        row(
          tr("Operation", "Операция"),
          c?.phase === "rolled_back"
            ? tr("Rolled back", "Выполнен откат")
            : same
              ? tr("Target versions installed", "Целевые версии установлены")
              : tr("Not upgraded", "До обновления"),
        ) +
        row(tr("Backup", "Резервная копия"), c ? esc(c.run_id) : tr("Created before upgrade", "Создаётся перед заменой")) +
        tr("<p>Network services are blocked in the VM. Upgraded packages remain inactive.</p>", "<p>Сетевые службы заблокированы в ВМ. После обновления пакеты остаются без активации.</p>") +
        actions(
          btn("check", !r, !!d.part),
          btn("apply", true, !!r && !same && !r.blockers.length),
          btn("rollback", false, same && c?.phase === "pending"),
          same ? go("recovery", tr("Continue to recovery", "К восстановлению")) : "",
        ),
    )
  );
}
function recovery() {
  verbs.restore = d.pending === "restore" ? tr("Resume restore", "Продолжить восстановление") : tr("Restore", "Восстановить");
  const im = d.image,
    g = d.pending === "restore" ? null : d.diagnosis;
  return (
    group(
      box(
        tr("VM services", "Службы ВМ"),
        Object.entries(d.units)
          .map(([k, v]) => row(esc(k), badge(v === "inactive" ? tr("Stopped", "Остановлена") : v)))
          .join("") +
          tr("<p>Consensus is disabled. ", "<p>Консенсус отключён. ") +
          (g?.local != null ? tr("Block ", "Блок ") + esc(g.local) : tr("Local RPC is unavailable for comparing block heights.", "Нет локального RPC для сравнения высот.")) +
          "</p>",
      ),
      box(
        tr("Diagnostics", "Диагностика"),
        row(tr("TrieDB partition", "Раздел TrieDB"), d.part ? tr("Mounted", "Подключён") : tr("No", "Нет")) +
          row(tr("node.toml file", "Файл node.toml"), d.config ? tr("On disk", "На диске") : tr("Missing", "Отсутствует")) +
          row(
            tr("Database and configuration check", "Проверка базы и настроек"),
            g ? badge(g.ok ? tr("Passed", "Пройдена") : tr("Failed", "Ошибка"), g.ok ? "good" : "warn") : tr("Not run", "Не запускалась"),
          ) +
          actions(btn("diagnose", !im)),
      ),
    ) +
    box(
      tr("Local backup", "Локальная копия"),
      row(tr("Contents", "Состав"), tr("TrieDB partition + node.toml", "Раздел TrieDB + node.toml")) +
        (d.pending !== "restore" && d.restored
          ? row(
              tr("Last restore", "Последнее восстановление"),
              badge(tr("Verified · ", "Сверено · ") + d.restored.count + tr(" × 4 MiB", " бл. по 4 МиБ"), "good"),
            )
          : "") +
        (im
          ? row(tr("Image", "Образ"), esc(im.serial) + " · " + time(im.at)) +
            row(
              tr("Partition SHA-256", "SHA-256 раздела"),
              '<code title="' +
                esc(im.sha) +
                '">' +
                esc(im.sha.slice(0, 16)) +
                "…" +
                esc(im.sha.slice(-12)) +
                "</code>",
            )
          : "") +
        tr("<p>Checksums, partition ID and package versions are checked before writing. Services stay stopped.</p>", "<p>Перед записью проверяются контрольные суммы, идентификатор раздела и версии пакетов. Службы не запускаются.</p>") +
        actions(
          btn("backup", !im, !!d.part && !im && d.installed.monad === "0.17.1"),
          btn("verify", false, !!im),
          btn("restore", true, !!im),
        ),
    )
  );
}
let readOnly = false;
const reports = [];

let source = 0,
  period = 6,
  filter = "ALL",
  plot = null;
const report = () => reports[source - 1];
const dateTime = (t) =>
  new Date(t * 1000).toLocaleString(tr("en-US", "ru-RU"), {
    timeZone: "UTC",
    dateStyle: "short",
    timeStyle: "short",
  }) + " UTC";
const labName = () => tr("VM ", "ВМ ") + (d?.lab || d?.serial?.match(/[0-9]{4}$/)?.[0] || "KVM") + tr(" · Lab", " · Лаборатория");
function labView(logs) {
  const list = box(
    page === "journal" ? tr("VM activity", "Операции на ВМ") : tr("Recent activity", "Последние операции"),
    logs || tr("<p>No activity yet.</p>", "<p>Операций пока нет.</p>"),
  );
  if (page === "journal") return list;
  if (["install", "upgrade", "recovery"].includes(page))
    return { install: installation, upgrade, recovery }[page]() + list;
  const machine = box(
    tr("Configuration", "Конфигурация"),
    row(tr("Profile", "Профиль"), "Testnet · Full Node") +
      row(tr("CPU and memory", "Процессор и память"), d.cpu + " vCPU · " + d.ram + tr(" GiB", " ГиБ")) +
      row(tr("Free on system volume", "Свободно в системе"), d.free + tr(" GiB", " ГиБ")) +
      row(tr("Packages", "Пакеты"), pair(d.installed)) +
      actions(go("upgrade", tr("Versions and upgrades", "Версии и обновления"))),
  );
  const services = box(
    tr("Isolated services", "Службы в изоляции"),
    Object.entries(d.units)
      .map(([k, v]) => row(esc(k), badge(v === "inactive" ? tr("Stopped", "Остановлена") : v)))
      .join("") + tr("<p>Sync and consensus participation are disabled in the lab.</p>", "<p>Синхронизация и участие в консенсусе на стенде отключены.</p>"),
  );
  const disks = box(
    tr("Drives", "Диски"),
    d.options
      .map((x) =>
        row(
          esc(x.serial),
          esc(x.size) +
            tr(" GiB · ", " ГиБ · ") +
            (x.serial === d.serial
              ? "TrieDB"
              : x.serial === d.home
                ? "/home/monad"
                : x.free
                  ? tr("free", "свободен")
                  : tr("in use", "занят")),
        ),
      )
      .join("") + actions(go("install", tr("Storage layout", "Размещение данных"))),
  );
  if (page === "home") return group(machine, services) + disks + list;
  if (page === "doctor")
    return (
      group(
        box(
          tr("Preflight diagnostics", "Предварительная диагностика"),
          row(tr("Checks", "Проверки"), esc(d.plan?.checks)) +
            row(tr("Failed", "Не пройдено"), esc(d.plan?.fails)) +
            "<p>" +
            esc(d.plan?.codes?.join(" · ") || tr("Start with a dry run under Installation.", "Выполните пробный запуск в разделе установки.")) +
            "</p>" +
            actions(go("install", tr("Installation profile", "Профиль установки"))),
        ),
        machine,
      ) + links()
    );
  if (page === "security")
    return (
      group(
        services,
        box(
          tr("Lab safeguards", "Защита стенда"),
          row(tr("Configuration", "Конфигурация"), d.config ? tr("On disk", "На диске") : tr("No file", "Нет файла")) +
            row(tr("Profile", "Профиль"), tr("No validator keys", "Без ключей валидатора")) +
            row(tr("Service startup", "Запуск служб"), tr("Blocked", "Заблокирован")) +
            row(tr("Access", "Доступ"), tr("Local session · SSH", "Локальный сеанс · SSH")),
        ),
      ) + links()
    );
  return services + links();
}
function links() {
  return box(
    tr("Select a snapshot to inspect", "Выберите снимок для анализа"),
    "<p>" +
      ({
        history: tr("RPC history is available in the full node snapshot.", "История запросов доступна в снимке Full Node."),
        vdp: tr("VDP data is available in the validator snapshot.", "Данные VDP доступны в снимке валидатора."),
      }[page] || tr("Load a node snapshot in JSON format. Processing stays in this browser.", "Загрузите JSON со снимком узла. Данные обрабатываются только в этом окне.")) +
      "</p>" +
      actions(
        ...reports.map((r, i) =>
          (page === "history" && !r.node_only) || (page === "vdp" && r.node_only)
            ? ""
            : '<button data-source="' + (i + 1) + '">' + esc(r.name) + " →</button>",
        ),
        tr("<button id=\"importData\">Open JSON</button>", "<button id=\"importData\">Открыть JSON</button>"),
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
    readOnly ? tr("Node snapshots", "Снимки узлов") : labName(),
    ...reports.map((y) => y.name + (y.id ? " #" + y.id : "")),
  ]
    .map((l, i) => '<option value="' + i + '">' + esc(l) + "</option>")
    .join("");
  $("#source").value = source;
  $("#sync").disabled = !x && busy;
  $("#sync").textContent = x ? tr("Download JSON", "Скачать JSON") : tr("Refresh data", "Обновить данные");
  $("#network").textContent = x?.network === "mainnet" ? "Mainnet" : "Testnet";
  $("#time").textContent = x ? dateTime(x.ts) : stamp ? time(stamp) : "";
  $("#mode").innerHTML = x
    ? tr("<b>Read only</b><br>Local snapshot<br>", "<b>Только чтение</b><br>Локальный снимок<br>") + dateTime(x.ts)
    : tr("<b>Isolated VM</b><br>QEMU · KVM<br>SSH access", "<b>Изолированная ВМ</b><br>QEMU · KVM<br>Доступ через SSH");
  if (readOnly && !x) {
    $("#mode").innerHTML = tr("<b>Read only</b><br>Local snapshots", "<b>Только чтение</b><br>Локальные снимки");
    $("#network").textContent = tr("Local", "Локально");
  }
  $("#sync").hidden = readOnly && !x;
  $("#notice").hidden = !!x;
  const title =
    '<div class="title"><h1>' +
    pages[page] +
    "</h1>" +
    badge(x ? tr("Snapshot · Read only", "Снимок · Только чтение") : readOnly ? tr("Read only", "Только чтение") : tr("KVM · Lab", "KVM · Лаборатория"), "violet") +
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
          tr("Read only", "Только чтение"),
          tr("<p>Logs and operations are available on a separate isolated VM. Settings from this snapshot are not applied.</p>", "<p>Журнал и операции доступны отдельно на изолированной ВМ. Настройки из снимка не переносятся.</p>") +
            (readOnly ? "" : actions(tr("<button data-source=\"0\">Open VM</button>", "<button data-source=\"0\">Перейти на ВМ</button>"))),
        ),
      );
    return;
  }
  if (readOnly) {
    body.innerHTML =
      title +
      box(
        tr("Node snapshots", "Снимки узлов"),
        tr("<p>Open one or more JSON files from gui/snapshot.py. Data stays in this browser. VM operations require the lab adapter.</p>", "<p>Откройте один или несколько файлов JSON из gui/snapshot.py. Данные остаются в браузере. Операции на ВМ доступны при запуске с адаптером лаборатории.</p>") +
          actions(tr("<button id=\"importData\" class=\"primary\">Choose snapshots</button>", "<button id=\"importData\" class=\"primary\">Выбрать снимки</button>")),
      );
    return;
  }
  if (!d) {
    body.innerHTML = title + tr("<p>Waiting for lab data…</p>", "<p>Ожидание данных лаборатории…</p>");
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
        (h.seconds == null ? "—" : esc(h.seconds) + tr("s", " с")) +
        "</span>" +
        badge(h.interrupted ? tr("Interrupted", "Прервано") : h.ok ? tr("Completed", "Успешно") : tr("Rejected", "Отклонено"), h.ok ? "good" : "warn") +
        "</div>",
    )
    .join("");
  const target = d.pending === "install" ? "install" : "recovery";
  const interrupted = d.pending === "restore" ? tr("Restore interrupted", "Восстановление прервано") : tr("Installation interrupted", "Установка прервана");
  const info =
    d.pending === "restore"
      ? tr("The image will be rechecked before resuming. Only changed blocks will be written.", "Перед продолжением образ будет проверен заново. Запишутся только отличающиеся блоки.")
      : d.resume
        ? tr("TrieDB partition found. Resume after verifying the database, keeping the current partitions.", "Раздел TrieDB найден. Установку можно продолжить после проверки базы, без повторной разметки.")
        : tr("Check the disks manually. Repartitioning is disabled.", "Требуется ручная проверка дисков. Повторная разметка отключена.");
  body.innerHTML =
    title +
    (d.pending && !busy
      ? '<div class="incident"><b>' +
        interrupted +
        "</b><div>" +
        info +
        "</div>" +
        (page !== target ? go(target, tr("View operation", "К операции")) : "") +
        "</div>"
      : "") +
    labView(logs);
}
window.addEventListener("resize", () => plot?.());
// Only the authenticated server response can supply update information.
let toolsReport = null, toolsTimer, deferred = "";
function renderTools() {
  const box = $("#toolsUpdate"), r = toolsReport;
  if (!r) return;
  const state = {
    current: tr("Up to date", "Актуальная версия"),
    available: tr("Update available", "Есть обновление"),
    recommended: tr("Recommended update", "Рекомендуемое обновление"),
    critical: tr("Critical update", "Критическое обновление"),
    unknown: r.source === "offline" ? tr("Offline", "Автономный режим") :
      tr("Latest version unknown", "Актуальная версия неизвестна"),
  };
  const changed = r.integrity !== "verified", critical = r.status === "critical";
  const separate = ["different", "unknown"].includes(r.watchdog);
  const hasUpdate = ["available", "recommended", "critical"].includes(r.status);
  const postponed = deferred === r.latest && !critical && !changed && !separate;
  const wasOpen = box.querySelector("details")?.open;
  box.hidden = false;
  box.dataset.severity = changed || critical ? "critical" : separate ? "recommended" : r.status;
  const label = changed ? tr("Check local integrity", "Проверьте целостность") :
    separate ? tr("Review watchdog copy", "Проверьте копию watchdog") : state[r.status];
  box.innerHTML = "<details" + (wasOpen || (!postponed && (changed || separate || hasUpdate)) ? " open" : "") +
    "><summary>Monad Tools " + esc(r.installed) + " · " + esc(label) +
    (hasUpdate ? " → " + esc(r.latest) : "") + "</summary>" +
    (changed ? "<p>" + tr("Unverified local files. Review before maintenance.", "Локальные файлы не проверены. Проверьте их перед обслуживанием.") +
      " " + esc(r.changed.join(", ")) + "</p>" : "") +
    (separate ? "<p>" + tr("Review /usr/local/bin/monad-watchdog separately.", "Отдельно проверьте /usr/local/bin/monad-watchdog.") + "</p>" : "") +
    (hasUpdate ? "<p><strong>" + esc(state[r.status]) + "</strong> · " + esc(r.summary[language]) + "</p>" : "") +
    (critical ? "<p>" + tr("Review before installation or recovery.", "Проверьте перед установкой или восстановлением.") + "</p>" : "") +
    (r.source === "stale" ? "<p>" + tr("The feed is unavailable. Check again later.", "Источник недоступен. Повторите проверку позже.") + "</p>" : "") +
    (r.checked ? "<p>" + tr("Last attempt", "Последняя попытка") + " · " + esc(new Date(r.checked * 1000).toLocaleString(language)) + "</p>" : "") +
    (hasUpdate ? '<a target="_blank" rel="noreferrer noopener" href="https://github.com/BeeHiveTeam/monad-tools/releases/tag/v' +
      esc(r.latest) + '">' + tr("View release", "Открыть релиз") + "</a>" : "") +
    "<p>" + tr("Review in the terminal", "Проверка в терминале") + " · <code>./monad-tools self-update --check</code></p>" +
    (hasUpdate && !changed ? "<p>" + tr("Close the dashboard before running", "Сначала закройте панель и выполните") +
      " <code>./monad-tools self-update --apply --confirm " + esc(r.latest) + "</code></p>" : "") +
    (hasUpdate && !critical && !changed && !separate ? '<button id="toolsLater">' +
      tr("Remind me later", "Напомнить позже") + "</button>" : "") + "</details>";
}

function receiveTools(report) {
  if (JSON.stringify(report) !== JSON.stringify(toolsReport)) {
    toolsReport = report;
    renderTools();
  }
  clearTimeout(toolsTimer);
  toolsTimer = setTimeout(async () => {
    try {
      const res = await fetch("/api", { headers });
      if (res.ok) receiveTools((await res.json()).tools);
      else if (res.status === 403) setAccess(false);
    } catch { /* Keep reports usable offline. */ }
  }, report ? 3600000 : 2500);
}

async function poll() {
  const res = await fetch("/api", { headers });
  if (res.status === 403) setAccess(false);
  if (!res.ok) throw Error();
  const j = await res.json();
  if (typeof j.readOnly !== "boolean") throw Error();
  setAccess(true);
  if ("tools" in j) receiveTools(j.tools);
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
    tr("Connection to the dashboard lost. Reopen the session link and check the log.", "Связь с панелью прервалась. Повторно откройте ссылку сеанса и проверьте журнал.");
}
async function start(action, confirm) {
  if ($("main").hidden || readOnly || busy || (source && action !== "inspect")) return;
  busy = true;
  draw();
  const request = ["plan", "install"].includes(action)
    ? { action, net, role, home, db, confirm }
    : { action, confirm };
  const res = await fetch("/api", { method: "POST", headers, body: JSON.stringify(request) });
  if (res.status === 403) setAccess(false);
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
  if (b.dataset.language) return chooseLanguage(b.dataset.language);
  const a = b.id;
  if (a === "toolsLater") {
    deferred = toolsReport.latest;
    $("#toolsUpdate details").open = false;
    setTimeout(() => { deferred = ""; renderTools(); }, 3600000);
    return;
  }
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
  $("#warning").textContent = (toolsReport?.status === "critical" ?
    tr("Critical Tools update available. Review before continuing. ", "Есть критическое обновление инструментов. Проверьте его перед продолжением. ") : "") + warnings[a];
  $("#phraseText").textContent = a.toUpperCase() + " " + (a === "install" ? home + " " + db : d.serial);
  $("#phrase").value = "";
  $("#accept").disabled = true;
  $("dialog").showModal();
  $("#phrase").focus();
};
$("#phrase").oninput = () =>
  ($("#accept").disabled = $("#phrase").value !== $("#phraseText").textContent);
if (key) {
  poll()
    .then(() => {
      if (!readOnly && !busy && (!d || ($("#notice").className === "error" && $("#notice").textContent)))
        return start("inspect");
    })
    .catch(failed);
}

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
      ? chip(tr("In sync", "Синхронизирована"))
      : d.syncing === true
        ? chip(tr("Syncing", "Синхронизация"), "gold")
        : chip(tr("Check height", "Проверить высоту"), "gold");
  const historyBox = () =>
    box(
      tr("RPC history", "История RPC"),
      rows([
        [tr("Blocks retrieved", "Блоки получены"), okCount("header") + tr(" of ", " из ") + tests.length],
        [tr("State retrieved", "Состояние получено"), okCount("state") + tr(" of ", " из ") + tests.length],
        [tr("Deepest successful probe", "Наибольшая успешная глубина"), depth ? fmt(depth) : "—"],
      ]),
      link("history", tr("Open", "Открыть")),
    );
  const testing = (x) =>
    x === "ok"
      ? chip(tr("Available", "Доступно"))
      : x === "unknown"
        ? chip(tr("No response", "Нет ответа"), "muted")
        : chip(tr("No data", "Нет данных"), "gold");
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
        tr("Block reads", "Чтение блоков"),
        '<div class="num">' +
          okCount("header") +
          tr(" <small>of ", " <small>из ") +
          tests.length +
          "</small></div><small>eth_getBlockByNumber</small>",
      ) +
      box(
        tr("Historical state", "Историческое состояние"),
        '<div class="num">' +
          okCount("state") +
          tr(" <small>of ", " <small>из ") +
          tests.length +
          "</small></div><small>eth_getBalance</small>",
      ) +
      "</div>" +
      box(
        tr("Sample from block ", "Выборка от блока ") + fmt(n.height),
        tr("<table class=\"probes\"><thead><tr><th>Depth</th><th>Block</th><th>Block time</th><th>RPC block</th><th>State</th></tr></thead><tbody>", "<table class=\"probes\"><thead><tr><th>Глубина</th><th>Блок</th><th>Время блока</th><th>Блок RPC</th><th>Состояние</th></tr></thead><tbody>") +
          list +
          "</tbody></table>",
      ) +
      note(
        tr("Depth is measured in blocks from the local tip. Each state probe reads the staking system contract balance at that block. The probes do not establish archive completeness or an exact retention boundary.", "Глубина указана в блоках от локальной высоты. Для состояния запрошен баланс системного контракта стейкинга на том же блоке. Проверены только перечисленные точки. Полнота архива и точная граница хранения не определялись."),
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
    !Number.isFinite(x) ? "—" : x.toLocaleString(tr("en-US", "ru-RU"), { maximumFractionDigits: m });
  const clock = (t) => new Date(t * 1000).toISOString().slice(11, 16);
  const stamp = (t) =>
    t
      ? new Date(t * 1000).toLocaleString(tr("en-US", "ru-RU"), {
          timeZone: "UTC",
          dateStyle: "short",
          timeStyle: "short",
        }) + " UTC"
      : "—";
  const statuses = {
    PASS: tr("Passed", "Пройдено"),
    WARN: tr("Warnings", "Внимание"),
    FAIL: tr("Errors", "Ошибки"),
    SKIP: tr("Skipped", "Пропущено"),
    INFO: tr("Info", "Сведения"),
  };
  const total = (code) => d.doctor.filter((x) => x[2] === code).length;
  const link = (k, txt = tr("Details", "Подробнее")) =>
    '<button class="link" data-go="' + k + '">' + txt + ic("next", 14) + "</button>";
  const chip = (txt, cl = "green") =>
    '<span class="chip ' + cl + '"><i class="dot"></i>' + txt + "</span>";
  const bool = (x, yes = tr("Yes", "Да"), no = tr("No", "Нет")) => (x == null ? "—" : x ? yes : no);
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
      tr("Node services", "Службы ноды"),
      rows(
        [
          ["monad-bft", tr("Consensus", "Консенсус")],
          ["monad-execution", tr("Execution", "Исполнение")],
          ["monad-rpc", "RPC"],
        ].map(([key, name]) => [
          name + " <small> · " + key + "</small>",
          r.services?.[key] === "active" ? chip(tr("Running", "Работает")) : chip(esc(r.services?.[key]), "gold"),
        ]),
      ),
      link("recovery", tr("Inspect", "Проверка")),
    );
  const act = () =>
    v.consensus == null
      ? chip(tr("Set unknown", "Сет неизвестен"), "muted")
      : v.consensus
        ? chip(tr("In the active set", "В активном сете"))
        : chip(tr("Outside the active set", "Вне активного сета"), "gold");
  const sync = () =>
    v.in_sync == null
      ? chip(tr("No data", "Нет данных"), "muted")
      : v.in_sync
        ? chip(tr("In sync", "Синхронизирован"))
        : chip(tr("Behind", "Отставание"), "gold");
  const vbox = () =>
    box(
      tr("MonadInfra registry", "Реестр MonadInfra"),
      rows([
        [
          tr("Compliance", "Статус проверок"),
          esc(v.compliance?.toUpperCase()),
          v.compliance === "green" ? "green" : "gold",
        ],
        [tr("VDP flag", "Флаг VDP"), bool(v.registry_vdp, tr("Yes", "Да"), tr("No", "Нет"))],
        [tr("Rotation window", "Окно ротации"), v.rotation === "in" ? tr("Inside", "Внутри") : v.rotation === "out" ? tr("Outside", "Вне окна") : "—"],
      ]),
      link("vdp", tr("View VDP", "Открыть VDP")),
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
      tr("Block height", "Высота блока"),
      fmt(r.local_height),
      tr("Public RPC <span class=\"break\">", "Публичный RPC <span class=\"break\">") + fmt(r.reference_height) + "</span>",
      "purple",
    ) +
    (full
      ? card(
          "perf",
          "vote",
          tr("Block commits", "Фиксации блоков"),
          fmt(q.current.commits),
          tr("Last hour · previous ", "За час · ранее ") + fmt(q.previous.commits),
          "green",
        )
      : card(
          "perf",
          "vote",
          tr("Votes cast", "Создано голосов"),
          fmt(q.current.votes_created),
          fmt(q.current.votes_created_per_100_observed_rounds) +
            tr(" per 100 rounds <span class=\"break\">in the last hour</span>", " на 100 раундов <span class=\"break\">за час</span>"),
          "green",
        )) +
    card(
      "network",
      "network",
      tr("Peers discovered", "Обнаружено пиров"),
      fmt(n.gauges.discovered_peers),
      tr("WireAuth sessions · ", "Сессий WireAuth · ") + fmt(n.gauges.live_sessions),
      "INFO",
    ) +
    card(
      "perf",
      "time",
      tr("Timeouts", "Тайм-ауты"),
      fmt(q.current.local_timeouts),
      tr("Last hour · previous ", "За час · ранее ") + fmt(q.previous.local_timeouts),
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
        tr("</b><small>checks</small></div></div><div class=\"statusgrid\">", "</b><small>проверок</small></div></div><div class=\"statusgrid\">") +
        labels +
        "</div>",
      link("doctor", tr("All checks", "Все проверки")),
    );
  }
  function chart() {
    let delay = series === "delay";
    return (
      '<section class="box chartbox"><div class="spread charthead"><h2>' +
      (delay ? (full ? tr("BFT latency", "Задержка BFT") : tr("Vote latency", "Задержка голосования")) : tr("Peers and sessions", "Пиры и сессии")) +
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
            tr("h</button>", " ч</button>"),
        )
        .join("") +
      tr("</div></div><div class=\"row legend\"></div><div class=\"chart\" role=\"img\" aria-label=\"Prometheus time series, UTC\" tabindex=\"0\"></div></section>", "</div></div><div class=\"row legend\"></div><div class=\"chart\" role=\"img\" aria-label=\"Временной ряд из Prometheus, UTC\" tabindex=\"0\"></div></section>")
    );
  }
  function draw() {
    const el = $(".chart");
    if (!el) return;
    const delay = series === "delay",
      keys = delay ? ["p99", "p50"] : ["peers", "sessions"],
      names = delay ? ["P99", "P50"] : [tr("Peers", "Пиры"), tr("Sessions", "Сессии")],
      unit = delay ? tr(" ms", " мс") : "";
    const start = d.ts - period * 3600,
      colors = ["#ac8dff", "#61dcb9"];
    const data = keys.map((k) => (d.series[k] || []).filter(([t]) => t >= start && t <= d.ts));
    const vals = data.flatMap((arr) => arr.map((a) => a[1]));
    if (!vals.length) {
      el.textContent = tr("No samples for this period", "Нет замеров за этот период");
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
      tr("Hourly comparison", "Сравнение по часам"),
      tr("<table><thead><tr><th>Metric</th><th>Last hour</th><th>Previous hour</th></tr></thead><tbody>", "<table><thead><tr><th>Показатель</th><th>За 1 ч</th><th>Ранее</th></tr></thead><tbody>") +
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
    "monad.authudp": tr("WireAuth events", "События WireAuth"),
    "ram.swap": tr("Swap in use", "Занятое место в swap"),
    "disk.role": tr("Disk role", "Назначение диска"),
    "sysctl.swappiness": tr("Swappiness", "Параметр swappiness"),
    ntp: tr("NTP synchronization", "Синхронизация NTP"),
    needrestart: tr("Automatic service restart", "Автоперезапуск служб"),
    "monad.authudp-peers": tr("Authenticated UDP peers", "Пиры Authenticated UDP"),
    "disk.sched": tr("Disk scheduler", "Планировщик диска"),
    "cpu.clock": tr("CPU frequency", "Частота CPU"),
    "disk.iops": tr("IOPS benchmark", "Тест IOPS"),
    "net.firewall": tr("Firewall", "Сетевой экран"),
    "monad.upstream": tr("Upstream validators", "Входящие связи валидатора"),
    "disk.os-free": tr("Free space", "Свободное место"),
    "ssh.passwordauth": tr("Password login", "Вход по паролю"),
    "ssh.rootlogin": tr("Root login", "Вход root"),
    "ram.total": tr("Memory", "Оперативная память"),
    hardware: tr("Hardware", "Оборудование"),
    security: tr("Security", "Безопасность"),
    monad: "Monad",
    os: tr("OS", "ОС"),
  };
  function ntpNote() {
    const nt = d.ntpsec;
    if (!nt || !d.doctor.some((a) => a[1] === "ntp" && a[2] === "FAIL")) return "";
    return (
      tr("<div class=\"clocknote\"><b>NTPsec follow-up</b><br>Monad Doctor did not recognize the NTPsec service. ", "<div class=\"clocknote\"><b>Повторная проверка NTPsec</b><br>Monad Doctor не распознал службу NTPsec. ") +
      (nt.synced ? tr("The system reports a synchronized clock", "Система подтверждает синхронизацию") : tr("Synchronization is unconfirmed", "Синхронизация не подтверждена")) +
      tr(". Selected source offset ", ". Смещение выбранного источника ") +
      fmt(nt.offset, 4) +
      tr(" ms. The original Doctor results appear below.</div>", " мс. Ниже сохранены исходные оценки Doctor.</div>")
    );
  }
  function doctor() {
    const statusesAll = { ALL: tr("All", "Все"), ...statuses },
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
        tr("Doctor results", "Результаты Doctor"),
        tr("<p class=\"sub\">Four sets of checks without disk benchmarks or root access. Verify SSH warnings separately with sshd -T as an administrator.</p>", "<p class=\"sub\">Четыре раздела без теста диска и без root. Проверьте предупреждения SSH отдельно через sshd -T с правами администратора.</p>") +
          rows(
            d.doctor
              .filter((a) => filter === "ALL" || a[2] === filter)
              .sort((a, b) => order.indexOf(a[2]) - order.indexOf(b[2]))
              .map(([section, k, status]) => [
                (doctorNames[k] || esc(k)) + " <small>· " + doctorNames[section] + "</small>",
                statuses[status],
                status,
              ]),
          ).replace("<div></div>", tr("<p>No results match this filter.</p>", "<p>Нет записей для этого фильтра</p>")),
      )
    );
  }
  function content() {
    const recovery = box(
      tr("Block height comparison", "Сравнение высот"),
      rows([
        [tr("Local RPC", "Локальный RPC"), fmt(r.local_height)],
        [tr("Public RPC", "Публичный RPC"), fmt(r.reference_height)],
        [tr("Public minus local", "Публичный минус локальный"), fmt(r.reference_minus_local)],
      ]),
    );
    const packages = box(
      tr("Node packages", "Пакеты узла"),
      rows(
        ["monad", "monad-services"].map((k) => [
          k,
          esc(u.installed?.[k]) + " / " + esc(u.recommended?.[k]),
        ]),
      ) + tr("<div class=\"read\">Installed / recommended for this network</div>", "<div class=\"read\">Установлено / рекомендовано для этой сети</div>"),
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
          commits: tr("Block commits", "Фиксации блоков"),
          rounds_qc: tr("QC rounds", "Раунды QC"),
          rounds_tc: tr("TC rounds", "Раунды TC"),
          local_timeouts: tr("Timeouts", "Тайм-ауты"),
        }) +
        "</div>" +
        note(
          tr("Local BFT events for the hour ending ", "Показаны локальные события BFT за час до ") +
            clock(q.until) +
            tr(" UTC. Commits count network blocks and do not measure blocks proposed by this node.", " UTC. Счётчик фиксаций учитывает блоки сети и не показывает, сколько блоков произвёл этот узел."),
        )
      );
    if (page === "perf")
      return (
        '<div class="duo">' +
        chart() +
        compare(q, {
          votes_created: tr("Votes cast", "Создано голосов"),
          proposals_created: tr("Proposals started", "Начато предложений"),
          rounds_qc: tr("QC rounds", "Раунды QC"),
          rounds_tc: tr("TC rounds", "Раунды TC"),
          local_timeouts: tr("Local timeouts", "Локальные тайм-ауты"),
        }) +
        "</div>" +
        note(
          tr("Votes per 100 rounds for the hour ending ", "Число голосов за час до ") +
            clock(q.until) +
            tr(" UTC · ", " UTC составило ") +
            fmt(q.current.votes_created_per_100_observed_rounds) +
            tr(" based on observed QC and TC rounds. Counters are sampled independently. This local metric does not represent an official validator score.", " в пересчёте на 100 наблюдаемых раундов QC и TC. Счётчики снимаются независимо. Это локальный показатель, а не официальный рейтинг валидатора."),
        )
      );
    if (page === "network")
      return (
        '<div class="duo">' +
        chart() +
        compare(n, {
          wireauth_buffer_drops: tr("WireAuth buffer", "Из буфера WireAuth"),
          udp_egress_drops: tr("Outbound UDP", "Исходящие UDP"),
          tcp_egress_drops: tr("Outbound TCP", "Исходящие TCP"),
          incompatible_chunks: tr("Incompatible chunks", "Несовместимые чанки"),
        }) +
        "</div>" +
        grid(
          box(
            tr("Connections", "Подключения"),
            rows([
              [tr("Peers discovered", "Обнаружено пиров"), fmt(n.gauges.discovered_peers)],
              [tr("WireAuth sessions", "Сессии WireAuth"), fmt(n.gauges.live_sessions)],
              ["Upstream", fmt(n.gauges.upstream)],
            ]),
          ),
          box(
            tr("UDP errors since boot", "Ошибки UDP с загрузки хоста"),
            rows([
              [tr("Inbound", "Входящие"), fmt(n.host_udp_since_boot.InErrors)],
              [tr("Receive buffer", "Буфер приёма"), fmt(n.host_udp_since_boot.RcvbufErrors)],
              [tr("Send buffer", "Буфер отправки"), fmt(n.host_udp_since_boot.SndbufErrors)],
            ]),
          ),
        ) +
        note(
          tr("The table counts dropped messages. WireAuth buffer drops are counted separately from UDP errors. A dash means no reliable measurement is available.", "В таблице показано число отброшенных сообщений. Потери в буфере WireAuth считаются отдельно от UDP. Прочерк означает, что нет надёжного измерения."),
        )
      );
    if (page === "vdp")
      return (
        grid(
          vbox(),
          box(
            tr("Validator #", "Валидатор №") + d.id,
            rows([
              [tr("Active set", "Активный набор"), act()],
              [tr("Syncing", "Синхронизация"), sync()],
              [tr("Metrics", "Метрики"), bool(v.has_metrics, tr("Reporting", "Поступают"))],
              [tr("Commission", "Комиссия"), v.commission_pct != null ? esc(v.commission_pct) + "%" : "—"],
              [tr("Recommended version", "Рекомендованная версия"), esc(v.expected_version)],
            ]),
          ),
        ) +
        note(
          tr("MonadInfra snapshot from ", "Публикация MonadInfra за ") +
            stamp(v.published_at) +
            tr(". VDP status, compliance and consensus participation are tracked separately. These fields do not indicate the amount delegated by the Foundation.", ". Статус VDP, результат проверок и участие в консенсусе учитываются раздельно. Сумма делегации фонда из этих полей не определяется."),
        )
      );
    if (page === "security")
      return (
        grid(
          box(
            tr("Metrics", "Метрики"),
            rows([
              ["BFT · 9143", bool(sec.native_9143, tr("Available", "Доступны"))],
              ["RPC · 9144", bool(sec.native_9144, tr("Available", "Доступны"))],
              [tr("Firewall", "Сетевой экран"), bool(sec.ufw_active, tr("Active", "Активен"), tr("Off", "Выключен"))],
            ]),
          ),
          box(
            tr("Configuration", "Конфигурация"),
            rows([
              [tr("node.toml permissions", "Права node.toml"), bool(sec.config_permissions)],
              [tr("Environment permissions", "Права окружения"), bool(sec.environment_permissions)],
              [tr("Obsolete setting removed", "Устаревший ключ удалён"), bool(sec.removed_key_absent)],
            ]),
          ),
        ) +
        note(
          tr("Checks ran without root privileges. A dash indicates unavailable data. Local metrics availability does not establish external access.", "Проверки выполнены без root. Прочерк означает отсутствие данных. Доступность локальных метрик не определяет доступ извне."),
        )
      );
    if (page === "upgrade")
      return (
        grid(
          packages,
          box(
            tr("Upgrade check", "Проверка обновления"),
            rows([
              [tr("Network", "Сеть"), esc(d.network)],
              [tr("Unresolved checks", "Нерешённые проверки"), fmt(u.blockers), u.blockers ? "gold" : ""],
              [
                full ? tr("Source", "Источник") : tr("MonadInfra version", "Версия по MonadInfra"),
                full ? "networks.json" : esc(v.expected_version),
              ],
            ]),
          ),
        ) +
        note(
          tr("Verify the signed announcement and resolve CLI warnings before changing packages. This report compares versions only.", "Перед изменением пакетов проверьте подписанный анонс и все замечания CLI. В этом отчёте доступна только сверка версий."),
        )
      );
    if (page === "recovery")
      return (
        grid(service(), recovery) +
        note(
          tr("Two consecutive requests provided these heights. Small differences are normal during sync. Restart, rollback and snapshot operations are disabled in this view.", "Высоты получены двумя последовательными запросами. Небольшая разница возможна даже при нормальной синхронизации. Перезапуск, откат и работа со снимками в этом окне отключены."),
        )
      );
    if (page === "install")
      return (
        grid(
          box(
            tr("Node configuration", "Параметры узла"),
            rows([
              [tr("Network", "Сеть"), esc(d.network)],
              ["Chain ID", q.chain_id],
              [tr("Monad version", "Версия Monad"), esc(u.installed?.monad)],
            ]),
          ),
          box(
            tr("Preparation", "Порядок подготовки"),
            tr("<p class=\"note\">1. Choose a node role and network.<br>2. Review disks and requirements in Monad Doctor.<br>3. Review the installation plan in your terminal.</p>", "<p class=\"note\">1. Выберите роль узла и сеть.<br>2. Сверьте диски и требования в Monad Doctor.<br>3. Проверьте план установки в терминале.</p>"),
            link("doctor", "Doctor"),
          ),
        ) + note(tr("This report shows the configuration at collection time. It cannot modify the server.", "Этот снимок показывает конфигурацию на момент сбора. Изменить сервер из него нельзя."))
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
      tr("Could not load the snapshot. Choose up to 12 Monad Tools JSON files, each up to 2 MiB.", "Не удалось открыть снимок. Выберите JSON из Monad Tools до 2 МиБ, максимум 12 снимков.");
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

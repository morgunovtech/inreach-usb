"""Every text of this tool that a person sees, in English and in Russian under the same key.
What macOS answers (the reason of a file error, a refusal of launchctl) is passed on as it is.

English unless `inreach-usb install --lang ru` was run: the choice is one word in the file
`lang` of the state folder.
"""

from __future__ import annotations

import re

from .config import Config

LANGUAGES = ("en", "ru")

TEXTS: dict[str, tuple[str, str]] = {
    # the notification
    "title_new": ("new tracks: {n}", "новых треков — {n}"),
    "title_changed": ("updated: {n}", "обновлено — {n}"),
    "title_failed": ("could not copy the tracks", "забрать не удалось"),
    "title_nothing": ("no new tracks", "новых треков нет"),
    "km": ("{km} km", "{km} км"),
    "span": ("{first} – {last}, {km} in all", "{first} – {last}, всего {km}"),
    "no_position": ("no positions", "без координат"),
    "sparse_one": (
        "⚠️ Sparse track: {share}% of the way is straight lines between points",
        "⚠️ Редкий трек: {share}% пути — прямые линии между точками",
    ),
    "sparse_many": ("⚠️ Sparse tracks: {days}", "⚠️ Редкие треки: {days}"),
    "more": (" (and {n} more)", " (и ещё {n})"),
    "all_there": ("Everything is already in ~/inReach-tracks", "Всё уже в ~/inReach-tracks"),
    # what went wrong
    "no_access": (
        "No access to the device's disk. System Settings → Privacy & Security → "
        "Files & Folders → allow “Removable Volumes”",
        "Нет доступа к диску прибора. Системные настройки → Конфиденциальность и безопасность → "
        "Файлы и папки → разрешить «Съёмные тома»",
    ),
    "interrupted": (
        "copying was interrupted ({why}), connect the device again",
        "копирование прервано ({why}), подключите прибор ещё раз",
    ),
    "not_saved": (
        "the state was not saved: check for free space on the Mac's disk",
        "состояние не записано: проверьте, есть ли место на диске Mac",
    ),
    "not_a_track": ("{name}: not a track, no GPX was made", "{name}: не похож на трек, GPX не сделан"),
    "broken_gpx": (
        "{name}: the recording is cut short, the GPX has what could be read",
        "{name}: запись оборвана, в GPX то, что прочиталось",
    ),
    "gpx_not_written": ("{name}: the GPX was not written ({why})", "{name}: GPX не записан ({why})"),
    "damaged_on_device": (
        "{name}: the recording on the device is damaged now, the earlier copy is kept",
        "{name}: на приборе запись теперь повреждена, оставлена прежняя копия",
    ),
    "copy_differs": (
        "{name}: the copy did not match the original, connect the device again",
        "{name}: копия не совпала с оригиналом, подключите прибор ещё раз",
    ),
    # Telegram
    "sent_track": ("Detailed track {when}", "Подробный маршрут {when}"),
    "sent_updated": ("Updated: the recording on the device has changed", "Обновлён: запись на приборе изменилась"),
    "cut_short": (
        "The recording is cut short, here is what could be read",
        "Запись оборвана, здесь то, что прочиталось",
    ),
    "title_refused": ("Telegram did not take the track", "Telegram не принял трек"),
    "no_token": (
        "the bot's token is not in the Keychain, run `inreach-usb telegram on` again",
        "в Связке ключей нет токена бота, запустите `inreach-usb telegram on` ещё раз",
    ),
    "ask_token": ("The bot's token (it is not shown): ", "Токен бота (на экране не виден): "),
    "not_a_token": ("this is not a bot's token", "это не похоже на токен бота"),
    "not_private": (
        "this chat is not a private one; a track shows where you live, so it goes to a private chat only",
        "это не личный чат; по треку видно, где вы живёте, поэтому он уходит только в личный",
    ),
    "token_not_kept": ("the Keychain did not take the token", "Связка ключей не приняла токен"),
    "no_answer": ("Telegram does not answer, try again later", "Telegram не отвечает, попробуйте позже"),
    "not_turned_on": ("sending is not turned on: {why}", "отправка не включена: {why}"),
    "not_changed": (
        "nothing has changed, new tracks go on to the same chat as before: {why}",
        "ничего не изменилось, новые треки идут в прежний чат: {why}",
    ),
    "turned_on": (
        "new tracks will go to your private chat with @{bot}",
        "новые треки будут приходить в личный чат с @{bot}",
    ),
    "turned_off": (
        "sending is off, the token is removed from the Keychain",
        "отправка выключена, токен из Связки ключей удалён",
    ),
    "token_left": (
        "sending is off, but the token is still in the Keychain: delete the item “inreach-usb” in Keychain Access",
        "отправка выключена, но токен бота остался: удалите запись «inreach-usb» в приложении «Связка ключей»",
    ),
    # the log
    "sent": ("sent to Telegram: {n}", "отправлено в Telegram: {n}"),
    "send_later": ("not sent yet, waiting for Telegram: {n}", "пока не отправлено, жду Telegram: {n}"),
    "folder_not_opened": ("the folder with the tracks did not open", "папка с треками не открылась"),
    "not_shown": (
        "the notification was not shown, it is repeated at the next run",
        "уведомление не показано, повторю при следующем запуске",
    ),
    # the commands
    "about": ("New tracks from a Garmin inReach over USB, as GPX", "Новые треки с Garmin inReach по USB, в GPX"),
    "help_run": (
        "copy new tracks from the connected device (what the LaunchAgent runs)",
        "забрать новые треки с подключённого прибора (это запускает LaunchAgent)",
    ),
    "help_quiet": (
        "say nothing when there is no device or nothing new",
        "молчать, если прибора нет или нового нет",
    ),
    "help_status": (
        "is the agent installed, is the device connected, what is in the folder",
        "стоит ли агент, подключён ли прибор, что в папке",
    ),
    "help_convert": (
        "make every GPX again from fit/ (after a change in the conversion)",
        "пересобрать все GPX из fit/ (после правки перевода)",
    ),
    "help_install": (
        "install the LaunchAgent and the command in ~/.local/bin",
        "поставить LaunchAgent и команду в ~/.local/bin",
    ),
    "help_lang": ("the language of notifications and commands", "язык уведомлений и команд"),
    "help_telegram": (
        "send new tracks to your private chat with your Telegram bot (off at first)",
        "присылать новые треки в личный чат с вашим ботом Telegram (сначала выключено)",
    ),
    "help_chat": (
        "your numeric Telegram id, the same as the id of your private chat with the bot",
        "ваш числовой id в Telegram, он же id вашего личного чата с ботом",
    ),
    "help_uninstall": ("remove them; the tracks stay", "убрать их; треки остаются"),
    "no_device": (
        "the device is not connected (no /Volumes/GARMIN/GARMIN/Activities)",
        "прибор не подключён (нет /Volumes/GARMIN/GARMIN/Activities)",
    ),
    "agent_on": ("agent:       running", "агент:    работает"),
    "agent_off": ("agent:       not installed (inreach-usb install)", "агент:    не установлен (inreach-usb install)"),
    "device_on": ("device:      connected", "прибор:   подключён"),
    "device_off": ("device:      not connected", "прибор:   не подключён"),
    "tracks": ("tracks:      {n} in {folder}", "треки:    {n} в {folder}"),
    "without_gpx": ("without GPX: {names}", "без GPX:  {names}"),
    "last_copy": ("last copy:   {at}", "забирал:  {at}"),
    "last_run": ("last run:    {at}", "проверял: {at}"),
    "never": ("never", "ещё ни разу"),
    "sending_on": ("telegram:    on", "telegram: включён"),
    "sending_off": ("telegram:    off", "telegram: выключен"),
    "unsent": ("not sent:    {names}", "не ушли:  {names}"),
    "unreadable": ("cannot be read", "не читается"),
    "not_fit": ("not a FIT file", "не файл FIT"),
    "broken": ("the recording is cut short", "запись оборвана"),
    "sparse_share": ("  ⚠️ sparse, {share} of the way in straight lines", "  ⚠️ редкий, {share} пути прямыми"),
    "track_line": ("{name}  {km}  points {points}, parts {parts}", "{name}  {km}  точек {points}, частей {parts}"),
    "installed": ("agent installed: {path}", "агент поставлен: {path}"),
    "removed": ("agent removed, the tracks are left in place", "агент убран, треки остались"),
    "was_not_installed": ("the agent was not installed", "агент не был установлен"),
}

# what state.json keeps as it was said, until the next connection
PROBLEMS = (
    "no_access",
    "interrupted",
    "not_saved",
    "not_a_track",
    "broken_gpx",
    "gpx_not_written",
    "damaged_on_device",
    "copy_differs",
    "no_token",
)

_index = 0


def use(lang: str) -> None:
    global _index
    _index = LANGUAGES.index(lang) if lang in LANGUAGES else 0


def current() -> str:
    return LANGUAGES[_index]


def t(key: str, **values: object) -> str:
    return TEXTS[key][_index].format(**values)


def retell(said: str) -> str:
    """A problem said earlier, perhaps in the other language, in the present one."""
    for key in PROBLEMS:
        for text in TEXTS[key]:
            pattern = re.sub(r"\\{(\w+)\\}", r"(?P<\1>.+)", re.escape(text))
            if found := re.fullmatch(pattern, said):
                return t(key, **found.groupdict())
    return said


def saved(cfg: Config) -> str:
    try:
        lang = cfg.lang_file.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return LANGUAGES[0]
    return lang if lang in LANGUAGES else LANGUAGES[0]


def save(cfg: Config, lang: str) -> None:
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    cfg.lang_file.write_text(f"{lang}\n", encoding="utf-8")

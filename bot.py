from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from seatable_api import Base
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters


logger = logging.getLogger(__name__)
MENU_ADD_TASK = "Добавить задачу"
MENU_LIST_TASKS = "Текущие задачи"
MENU_HELP = "Помощь"
DUE_WEEK = "due:week"
DUE_TWO_WEEKS = "due:two_weeks"
DUE_MANUAL = "due:manual"
DUE_NONE = "due:none"
ACCESS_APPROVE_PREFIX = "access:approve:"
ACCESS_REJECT_PREFIX = "access:reject:"


def _as_bool(value: str | None, *, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _csv_ints(value: str | None) -> set[int]:
    if not value:
        return set()
    return {int(item.strip()) for item in value.split(",") if item.strip()}


def _csv_strings(value: str | None) -> set[str]:
    if not value:
        return set()
    return {item.strip().lower() for item in value.split(",") if item.strip()}


def _as_int(value: str | None, *, default: int) -> int:
    if value is None or value == "":
        return default
    return int(value)


def _json_object(value: str | None) -> dict[str, Any]:
    if not value:
        return {}

    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("SEATABLE_EXTRA_FIELDS must be a JSON object")
    return parsed


def _required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _normalize_due_date(value: str) -> str:
    value = value.strip()
    for date_format in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, date_format).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Use due date format YYYY-MM-DD, DD.MM.YYYY, or DD/MM/YYYY")


def _parse_reminder_time(value: str) -> time:
    try:
        hour, minute = value.split(":", maxsplit=1)
        return time(hour=int(hour), minute=int(minute))
    except ValueError as exc:
        raise ValueError("REMINDER_TIME must be in HH:MM format") from exc


def _parse_task_payload(text: str) -> tuple[str, str | None]:
    task_text, separator, due_date = text.partition("|")
    task_text = task_text.strip()
    if not separator:
        return task_text, None
    return task_text, _normalize_due_date(due_date)


def _today(settings: Settings) -> date:
    return datetime.now(ZoneInfo(settings.timezone_name)).date()


def _manual_day_to_due_date(day_text: str, settings: Settings) -> str:
    day_text = day_text.strip()
    if any(separator in day_text for separator in ("-", ".", "/")):
        return _normalize_due_date(day_text)

    try:
        day = int(day_text)
    except ValueError as exc:
        raise ValueError("Введите день месяца числом, например 25, или дату 2026-04-25.") from exc

    if day < 1 or day > 31:
        raise ValueError("День месяца должен быть от 1 до 31.")

    today = _today(settings)
    year = today.year
    month = today.month
    for _ in range(12):
        try:
            candidate = date(year, month, day)
        except ValueError:
            month += 1
            if month > 12:
                month = 1
                year += 1
            continue

        if candidate >= today:
            return candidate.isoformat()

        month += 1
        if month > 12:
            month = 1
            year += 1

    raise ValueError("Не получилось подобрать дату для этого дня месяца.")


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    seatable_api_token: str
    seatable_server_url: str
    seatable_table_name: str
    request_number_column: str = "Name"
    task_column: str = "Task"
    request_number_prefix: str = "REQ"
    created_at_column: str | None = None
    due_date_column: str | None = None
    file_column: str | None = None
    source_column: str | None = None
    telegram_user_column: str | None = None
    status_column: str | None = None
    default_status: str | None = None
    apply_default: bool = True
    extra_fields: dict[str, Any] = field(default_factory=dict)
    allowed_telegram_user_ids: set[int] = field(default_factory=set)
    admin_telegram_user_ids: set[int] = field(default_factory=set)
    approved_users_file: Path = Path(".approved_users.json")
    add_task_from_any_text: bool = True
    reminder_enabled: bool = True
    reminder_days_before: int = 1
    reminder_time: time = time(hour=9)
    timezone_name: str = "Asia/Yekaterinburg"
    reminders_file: Path = Path(".task_reminders.json")
    task_list_limit: int = 10
    done_statuses: set[str] = field(default_factory=lambda: {"done", "completed", "complete", "готово", "завершено"})

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()

        return cls(
            telegram_bot_token=_required_env("TELEGRAM_BOT_TOKEN"),
            seatable_api_token=_required_env("SEATABLE_API_TOKEN"),
            seatable_server_url=os.getenv("SEATABLE_SERVER_URL", "https://cloud.seatable.io"),
            seatable_table_name=os.getenv("SEATABLE_TABLE_NAME", "Tasks"),
            request_number_column=os.getenv("SEATABLE_REQUEST_NUMBER_COLUMN", "Name"),
            task_column=os.getenv("SEATABLE_TASK_COLUMN", "Task"),
            request_number_prefix=os.getenv("REQUEST_NUMBER_PREFIX", "REQ"),
            created_at_column=os.getenv("SEATABLE_CREATED_AT_COLUMN") or None,
            due_date_column=os.getenv("SEATABLE_DUE_DATE_COLUMN") or None,
            file_column=os.getenv("SEATABLE_FILE_COLUMN") or None,
            source_column=os.getenv("SEATABLE_SOURCE_COLUMN") or None,
            telegram_user_column=os.getenv("SEATABLE_TELEGRAM_USER_COLUMN") or None,
            status_column=os.getenv("SEATABLE_STATUS_COLUMN") or None,
            default_status=os.getenv("SEATABLE_DEFAULT_STATUS") or None,
            apply_default=_as_bool(os.getenv("SEATABLE_APPLY_DEFAULT"), default=True),
            extra_fields=_json_object(os.getenv("SEATABLE_EXTRA_FIELDS")),
            allowed_telegram_user_ids=_csv_ints(os.getenv("ALLOWED_TELEGRAM_USER_IDS")),
            admin_telegram_user_ids=_csv_ints(os.getenv("ADMIN_TELEGRAM_USER_IDS")),
            approved_users_file=Path(os.getenv("APPROVED_USERS_FILE", ".approved_users.json")),
            add_task_from_any_text=_as_bool(os.getenv("ADD_TASK_FROM_ANY_TEXT"), default=True),
            reminder_enabled=_as_bool(os.getenv("REMINDER_ENABLED"), default=True),
            reminder_days_before=_as_int(os.getenv("REMINDER_DAYS_BEFORE"), default=1),
            reminder_time=_parse_reminder_time(os.getenv("REMINDER_TIME", "09:00")),
            timezone_name=os.getenv("TIMEZONE", "Asia/Yekaterinburg"),
            reminders_file=Path(os.getenv("REMINDERS_FILE", ".task_reminders.json")),
            task_list_limit=_as_int(os.getenv("TASK_LIST_LIMIT"), default=10),
            done_statuses=_csv_strings(os.getenv("TASK_DONE_STATUSES"))
            or {"done", "completed", "complete", "готово", "завершено"},
        )


class SeaTableTasks:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._base = Base(settings.seatable_api_token, settings.seatable_server_url)
        self._auth_lock = asyncio.Lock()
        self._authenticated = False

    async def add_task(
        self,
        text: str,
        due_date: str | None,
        update: Update,
        files: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        await self._ensure_auth()
        row = self._build_row(text, due_date, update, files or [])
        return await asyncio.to_thread(
            self._base.append_row,
            self.settings.seatable_table_name,
            row,
            self.settings.apply_default,
        )

    async def list_tasks(self) -> list[dict[str, Any]]:
        await self._ensure_auth()
        rows = await asyncio.to_thread(
            self._base.list_rows,
            self.settings.seatable_table_name,
            limit=self.settings.task_list_limit,
        )
        return rows or []

    async def upload_file(self, name: str, content: bytes) -> dict[str, Any]:
        await self._ensure_auth()
        return await asyncio.to_thread(self._base.upload_bytes_file, name, content, file_type="file")

    async def _ensure_auth(self) -> None:
        if self._authenticated:
            return

        async with self._auth_lock:
            if self._authenticated:
                return
            await asyncio.to_thread(self._base.auth)
            self._authenticated = True

    def _build_row(
        self,
        text: str,
        due_date: str | None,
        update: Update,
        files: list[dict[str, Any]],
    ) -> dict[str, Any]:
        row: dict[str, Any] = dict(self.settings.extra_fields)
        row[self.settings.request_number_column] = self._new_request_number()
        row[self.settings.task_column] = text

        if self.settings.created_at_column:
            row[self.settings.created_at_column] = datetime.now(timezone.utc).isoformat()

        if self.settings.due_date_column and due_date:
            row[self.settings.due_date_column] = due_date

        if self.settings.file_column and files:
            row[self.settings.file_column] = files

        if self.settings.source_column:
            row[self.settings.source_column] = "Telegram"

        if self.settings.telegram_user_column and update.effective_user:
            user = update.effective_user
            row[self.settings.telegram_user_column] = (
                f"https://t.me/{user.username}" if user.username else f"tg://user?id={user.id}"
            )

        if self.settings.status_column and self.settings.default_status:
            row[self.settings.status_column] = self.settings.default_status

        return row

    def _new_request_number(self) -> str:
        timestamp = datetime.now(ZoneInfo(self.settings.timezone_name)).strftime("%Y%m%d-%H%M%S")
        return f"{self.settings.request_number_prefix}-{timestamp}"


class ReminderStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self.path.open("r", encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, list):
            return []
        return data

    def add(self, reminder: dict[str, Any]) -> None:
        reminders = self.load()
        reminders.append(reminder)
        self._save(reminders)

    def mark_sent(self, reminder_id: str) -> None:
        reminders = self.load()
        for reminder in reminders:
            if reminder.get("id") == reminder_id:
                reminder["sent"] = True
                reminder["sent_at"] = datetime.now(timezone.utc).isoformat()
                break
        self._save(reminders)

    def _save(self, reminders: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as file:
            json.dump(reminders, file, ensure_ascii=False, indent=2)


class ApprovedUserStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> set[int]:
        if not self.path.exists():
            return set()
        with self.path.open("r", encoding="utf-8") as file:
            data = json.load(file)
        if not isinstance(data, list):
            return set()
        return {int(user_id) for user_id in data}

    def add(self, user_id: int) -> None:
        users = self.load()
        users.add(user_id)
        self._save(users)

    def remove(self, user_id: int) -> None:
        users = self.load()
        users.discard(user_id)
        self._save(users)

    def _save(self, users: set[int]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as file:
            json.dump(sorted(users), file, ensure_ascii=False, indent=2)


def _reminder_datetime(settings: Settings, due_date: str) -> datetime:
    tz = ZoneInfo(settings.timezone_name)
    due = date.fromisoformat(due_date)
    reminder_date = due - timedelta(days=settings.reminder_days_before)
    return datetime.combine(reminder_date, settings.reminder_time, tzinfo=tz)


def _schedule_reminder(application: Application, reminder: dict[str, Any]) -> None:
    if not application.job_queue:
        logger.warning("Reminder was not scheduled because JobQueue is unavailable")
        return

    when = datetime.fromisoformat(reminder["reminder_at"])
    if when <= datetime.now(when.tzinfo):
        return

    application.job_queue.run_once(
        send_due_reminder,
        when=when,
        data=reminder,
        name=f"task-reminder-{reminder['id']}",
    )


async def schedule_due_reminder(
    application: Application,
    settings: Settings,
    store: ReminderStore,
    chat_id: int,
    task_text: str,
    due_date: str | None,
) -> None:
    if not settings.reminder_enabled or not due_date:
        return

    reminder_at = _reminder_datetime(settings, due_date)
    if reminder_at <= datetime.now(reminder_at.tzinfo):
        return

    reminder = {
        "id": str(uuid4()),
        "chat_id": chat_id,
        "task_text": task_text,
        "due_date": due_date,
        "reminder_at": reminder_at.isoformat(),
        "sent": False,
    }
    store.add(reminder)
    _schedule_reminder(application, reminder)


async def send_due_reminder(context: ContextTypes.DEFAULT_TYPE) -> None:
    reminder = context.job.data
    store: ReminderStore = context.application.bot_data["reminder_store"]
    await context.bot.send_message(
        chat_id=reminder["chat_id"],
        text=f"Напоминание: срок задачи подходит.\n\n{reminder['task_text']}\nСрок: {reminder['due_date']}",
    )
    store.mark_sent(reminder["id"])


async def schedule_existing_reminders(application: Application) -> None:
    store: ReminderStore = application.bot_data["reminder_store"]
    for reminder in store.load():
        if not reminder.get("sent"):
            _schedule_reminder(application, reminder)


def _is_allowed(settings: Settings, update: Update, approved_users: ApprovedUserStore | None = None) -> bool:
    if not settings.admin_telegram_user_ids and not settings.allowed_telegram_user_ids:
        return True
    if not update.effective_user:
        return False
    user_id = update.effective_user.id
    if user_id in settings.admin_telegram_user_ids or user_id in settings.allowed_telegram_user_ids:
        return True
    return bool(approved_users and user_id in approved_users.load())


def _context_allows(context: ContextTypes.DEFAULT_TYPE, update: Update) -> bool:
    settings: Settings = context.application.bot_data["settings"]
    approved_users: ApprovedUserStore = context.application.bot_data["approved_users"]
    return _is_allowed(settings, update, approved_users)


def access_request_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Одобрить", callback_data=f"{ACCESS_APPROVE_PREFIX}{user_id}"),
                InlineKeyboardButton("Отклонить", callback_data=f"{ACCESS_REJECT_PREFIX}{user_id}"),
            ]
        ]
    )


def _user_label(update: Update) -> str:
    user = update.effective_user
    if not user:
        return "Неизвестный пользователь"
    link = f"https://t.me/{user.username}" if user.username else f"tg://user?id={user.id}"
    return f"{user.full_name} ({user.id})\n{link}"


async def request_access(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not update.effective_user or not update.message:
        return

    if not settings.admin_telegram_user_ids:
        await update.message.reply_text("У вас нет доступа к этому боту.")
        return

    await update.message.reply_text("Доступ пока не одобрен. Заявка отправлена администратору.")
    for admin_id in settings.admin_telegram_user_ids:
        await context.bot.send_message(
            chat_id=admin_id,
            text=f"Новая заявка на доступ к боту:\n\n{_user_label(update)}",
            reply_markup=access_request_keyboard(update.effective_user.id),
        )


async def access_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not query.data:
        return

    settings: Settings = context.application.bot_data["settings"]
    if not update.effective_user or update.effective_user.id not in settings.admin_telegram_user_ids:
        await query.message.reply_text("Только администратор может одобрять доступ.")
        return

    if query.data.startswith(ACCESS_APPROVE_PREFIX):
        user_id = int(query.data.removeprefix(ACCESS_APPROVE_PREFIX))
        approved_users: ApprovedUserStore = context.application.bot_data["approved_users"]
        approved_users.add(user_id)
        await query.edit_message_text(f"Доступ одобрен для пользователя {user_id}.")
        await context.bot.send_message(chat_id=user_id, text="Доступ к боту одобрен. Можно пользоваться.", reply_markup=menu_keyboard())
    elif query.data.startswith(ACCESS_REJECT_PREFIX):
        user_id = int(query.data.removeprefix(ACCESS_REJECT_PREFIX))
        approved_users: ApprovedUserStore = context.application.bot_data["approved_users"]
        approved_users.remove(user_id)
        await query.edit_message_text(f"Доступ отклонён для пользователя {user_id}.")
        await context.bot.send_message(chat_id=user_id, text="Заявка на доступ к боту отклонена.")


def _command_payload(update: Update) -> str:
    if not update.message or not update.message.text:
        return ""
    parts = update.message.text.split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[MENU_ADD_TASK, MENU_LIST_TASKS], [MENU_HELP]],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие или напишите задачу",
    )


def due_date_keyboard(settings: Settings) -> InlineKeyboardMarkup:
    today = _today(settings)
    week = today + timedelta(days=7)
    two_weeks = today + timedelta(days=14)
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(f"Через неделю ({week.isoformat()})", callback_data=DUE_WEEK)],
            [InlineKeyboardButton(f"Через две недели ({two_weeks.isoformat()})", callback_data=DUE_TWO_WEEKS)],
            [InlineKeyboardButton("Выбрать день месяца вручную", callback_data=DUE_MANUAL)],
            [InlineKeyboardButton("Без срока", callback_data=DUE_NONE)],
        ]
    )


def _format_task(row: dict[str, Any], settings: Settings, index: int) -> str:
    title = str(row.get(settings.task_column) or "Без названия").strip()
    due_date = row.get(settings.due_date_column) if settings.due_date_column else None
    status = row.get(settings.status_column) if settings.status_column else None
    files = row.get(settings.file_column) if settings.file_column else None

    parts = [f"{index}. {title}"]
    details = []
    if due_date:
        details.append(f"срок: {due_date}")
    if status:
        details.append(f"статус: {status}")
    if files:
        details.append("есть файл")
    if details:
        parts.append("   " + ", ".join(details))
    return "\n".join(parts)


def _is_done_task(row: dict[str, Any], settings: Settings) -> bool:
    if not settings.status_column:
        return False
    status = row.get(settings.status_column)
    return bool(status and str(status).strip().lower() in settings.done_statuses)


def _store_pending_task(context: ContextTypes.DEFAULT_TYPE, task_text: str, files: list[dict[str, Any]] | None = None) -> None:
    context.user_data["pending_task"] = {
        "task_text": task_text,
        "files": files or [],
    }
    context.user_data.pop("awaiting_manual_due_day", None)


def _pop_pending_task(context: ContextTypes.DEFAULT_TYPE) -> dict[str, Any] | None:
    context.user_data.pop("awaiting_manual_due_day", None)
    return context.user_data.pop("pending_task", None)


def _pending_task(context: ContextTypes.DEFAULT_TYPE) -> dict[str, Any] | None:
    pending = context.user_data.get("pending_task")
    return pending if isinstance(pending, dict) else None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not _context_allows(context, update):
        await request_access(update, context)
        return

    await update.message.reply_text(
        "Готов добавлять задачи в SeaTable.\n\n"
        "Напишите задачу обычным сообщением или используйте:\n"
        "/add Купить билеты\n\n"
        "После текста задачи я предложу выбрать срок кнопками.\n"
        "Можно указать срок сразу после |, например:\n"
        "/add Купить билеты | 2026-04-25",
        reply_markup=menu_keyboard(),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await start(update, context)


async def tasks_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_tasks(update, context)


async def ask_due_date(update: Update, context: ContextTypes.DEFAULT_TYPE, task_text: str) -> None:
    settings: Settings = context.application.bot_data["settings"]
    await update.message.reply_text(
        f"Выберите срок для задачи:\n{task_text}",
        reply_markup=due_date_keyboard(settings),
    )


async def create_pending_task(update: Update, context: ContextTypes.DEFAULT_TYPE, due_date: str | None) -> None:
    settings: Settings = context.application.bot_data["settings"]
    pending = _pop_pending_task(context)
    if not pending:
        target = update.callback_query.message if update.callback_query else update.message
        await target.reply_text("Не нашёл задачу для выбранного срока. Напишите задачу ещё раз.", reply_markup=menu_keyboard())
        return

    task_text = str(pending["task_text"])
    files = pending.get("files") or []
    await create_task(update, context, task_text, due_date, files=files)


async def create_task(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    task_text: str,
    due_date: str | None,
    files: list[dict[str, Any]] | None = None,
) -> None:
    settings: Settings = context.application.bot_data["settings"]
    tasks: SeaTableTasks = context.application.bot_data["tasks"]
    target = update.callback_query.message if update.callback_query else update.message

    if due_date and not settings.due_date_column:
        await target.reply_text(
            "Срок выбран, но в .env не настроена колонка SEATABLE_DUE_DATE_COLUMN.",
            reply_markup=menu_keyboard(),
        )
        return

    try:
        row = await tasks.add_task(task_text, due_date, update, files=files)
    except Exception:
        logger.exception("Failed to append SeaTable row")
        await target.reply_text("Не получилось добавить задачу в SeaTable. Проверьте настройки и логи.")
        return

    if not row:
        await target.reply_text("SeaTable не добавил строку. Проверьте название таблицы и колонок.")
        return

    if due_date and update.effective_chat:
        store: ReminderStore = context.application.bot_data["reminder_store"]
        await schedule_due_reminder(context.application, settings, store, update.effective_chat.id, task_text, due_date)

    prefix = "Задача с файлом добавлена" if files else "Задача добавлена"
    if due_date:
        await target.reply_text(f"{prefix}. Срок: {due_date}.", reply_markup=menu_keyboard())
    else:
        await target.reply_text(f"{prefix}.", reply_markup=menu_keyboard())


async def due_date_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    settings: Settings = context.application.bot_data["settings"]
    if not _context_allows(context, update):
        await query.message.reply_text("У вас нет доступа к этому боту.", reply_markup=menu_keyboard())
        return

    pending = _pending_task(context)
    if not pending:
        await query.message.reply_text("Не нашёл задачу для выбранного срока. Напишите задачу ещё раз.", reply_markup=menu_keyboard())
        return

    today = _today(settings)
    if query.data == DUE_WEEK:
        await create_pending_task(update, context, (today + timedelta(days=7)).isoformat())
    elif query.data == DUE_TWO_WEEKS:
        await create_pending_task(update, context, (today + timedelta(days=14)).isoformat())
    elif query.data == DUE_MANUAL:
        context.user_data["awaiting_manual_due_day"] = True
        await query.message.reply_text(
            "Введите день месяца числом, например 25. Можно также написать полную дату: 2026-04-25 или 25.04.2026.",
            reply_markup=menu_keyboard(),
        )
    elif query.data == DUE_NONE:
        await create_pending_task(update, context, None)


async def add_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = _command_payload(update)
    if not text:
        await update.message.reply_text("Напишите задачу после команды: /add Текст задачи")
        return
    await _add_task(update, context, text)


async def menu_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _context_allows(context, update):
        await request_access(update, context)
        return

    text = (update.message.text or "").strip()
    if text == MENU_LIST_TASKS:
        await show_tasks(update, context)
    elif text == MENU_ADD_TASK:
        await update.message.reply_text(
            "Напишите текст задачи. После этого я предложу выбрать срок кнопками.\n\n"
            "Можно сразу со сроком:\n/add Текст задачи | 2026-04-25",
            reply_markup=menu_keyboard(),
        )
    elif text == MENU_HELP:
        await start(update, context)


async def show_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not _context_allows(context, update):
        await request_access(update, context)
        return

    tasks: SeaTableTasks = context.application.bot_data["tasks"]
    try:
        rows = await tasks.list_tasks()
    except Exception:
        logger.exception("Failed to list SeaTable rows")
        await update.message.reply_text("Не получилось получить задачи из SeaTable.", reply_markup=menu_keyboard())
        return

    current_rows = [row for row in rows if not _is_done_task(row, settings)]
    if not current_rows:
        await update.message.reply_text("Текущих задач не нашёл.", reply_markup=menu_keyboard())
        return

    lines = [_format_task(row, settings, index) for index, row in enumerate(current_rows, start=1)]
    await update.message.reply_text("Текущие задачи:\n\n" + "\n\n".join(lines), reply_markup=menu_keyboard())


async def add_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    text = (update.message.text or "").strip()
    if not text:
        return

    if not _context_allows(context, update):
        await request_access(update, context)
        return

    if not settings.add_task_from_any_text:
        return

    if context.user_data.get("awaiting_manual_due_day") and _pending_task(context):
        try:
            due_date = _manual_day_to_due_date(text, settings)
        except ValueError as exc:
            await update.message.reply_text(str(exc), reply_markup=menu_keyboard())
            return
        await create_pending_task(update, context, due_date)
        return

    await _add_task(update, context, text)


async def add_from_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not _context_allows(context, update):
        await request_access(update, context)
        return

    if not settings.file_column:
        await update.message.reply_text("Чтобы передавать файлы, задайте SEATABLE_FILE_COLUMN в .env.")
        return

    message = update.message
    if not message:
        return

    file_name = ""
    telegram_file = None
    if message.document:
        file_name = message.document.file_name or f"telegram_file_{message.document.file_unique_id}"
        telegram_file = await message.document.get_file()
    elif message.video:
        file_name = message.video.file_name or f"telegram_video_{message.video.file_unique_id}.mp4"
        telegram_file = await message.video.get_file()
    elif message.audio:
        file_name = message.audio.file_name or f"telegram_audio_{message.audio.file_unique_id}.mp3"
        telegram_file = await message.audio.get_file()
    elif message.voice:
        file_name = f"telegram_voice_{message.voice.file_unique_id}.ogg"
        telegram_file = await message.voice.get_file()
    elif message.photo:
        photo = message.photo[-1]
        file_name = f"telegram_photo_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}.jpg"
        telegram_file = await photo.get_file()

    if not telegram_file:
        await message.reply_text("Не нашёл файл в сообщении.")
        return

    caption = (message.caption or "").strip()
    text = caption or file_name
    tasks: SeaTableTasks = context.application.bot_data["tasks"]

    try:
        task_text, due_date = _parse_task_payload(text)
        content = bytes(await telegram_file.download_as_bytearray())
        uploaded_file = await tasks.upload_file(file_name, content)
    except ValueError as exc:
        await message.reply_text(str(exc))
        return
    except Exception:
        logger.exception("Failed to upload Telegram file to SeaTable")
        await message.reply_text("Не получилось загрузить файл в SeaTable. Проверьте file-колонку и логи.")
        return

    if not task_text:
        await message.reply_text("Напишите текст задачи в подписи к файлу или отправьте файл без подписи.", reply_markup=menu_keyboard())
        return

    if due_date:
        await create_task(update, context, task_text, due_date, files=[uploaded_file])
        return

    _store_pending_task(context, task_text, files=[uploaded_file])
    await ask_due_date(update, context, task_text)


async def _add_task(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    settings: Settings = context.application.bot_data["settings"]
    if not _context_allows(context, update):
        await request_access(update, context)
        return

    try:
        task_text, due_date = _parse_task_payload(text)
        if not task_text:
            await update.message.reply_text("Напишите текст задачи перед сроком.")
            return
    except ValueError as exc:
        await update.message.reply_text(str(exc))
        return

    if due_date:
        await create_task(update, context, task_text, due_date)
        return

    _store_pending_task(context, task_text)
    await ask_due_date(update, context, task_text)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Telegram update failed", exc_info=context.error)


def build_application(settings: Settings) -> Application:
    application = Application.builder().token(settings.telegram_bot_token).post_init(schedule_existing_reminders).build()
    application.bot_data["settings"] = settings
    application.bot_data["tasks"] = SeaTableTasks(settings)
    application.bot_data["reminder_store"] = ReminderStore(settings.reminders_file)
    application.bot_data["approved_users"] = ApprovedUserStore(settings.approved_users_file)

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("add", add_command))
    application.add_handler(CommandHandler("tasks", tasks_command))
    application.add_handler(CallbackQueryHandler(access_callback, pattern="^access:"))
    application.add_handler(CallbackQueryHandler(due_date_callback, pattern="^due:"))
    application.add_handler(MessageHandler(filters.ATTACHMENT, add_from_file))
    application.add_handler(MessageHandler(filters.Regex(f"^({MENU_ADD_TASK}|{MENU_LIST_TASKS}|{MENU_HELP})$"), menu_text))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, add_from_text))
    application.add_error_handler(error_handler)
    return application


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.set_event_loop(asyncio.new_event_loop())
    settings = Settings.from_env()
    application = build_application(settings)
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()

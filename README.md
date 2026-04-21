# Telegram bot for SeaTable tasks

Бот принимает задачи в Telegram и добавляет их строками в таблицу SeaTable.

## Что умеет

- `/add Текст задачи` добавляет задачу в SeaTable.
- `/add Текст задачи | 2026-04-25` добавляет задачу со сроком.
- Если срок не указан, бот предложит выбрать дату кнопками.
- Обычное текстовое сообщение тоже может добавлять задачу.
- Документ или фото с подписью добавляет задачу с файлом.
- По задачам со сроком бот отправляет напоминание.
- В Telegram есть меню с кнопками и просмотром текущих задач.
- Названия таблицы и колонок задаются через `.env`.
- Можно ограничить доступ списком Telegram user ID.
- Можно включить заявки на доступ с одобрением администратором.
- Можно добавлять фиксированные поля в каждую строку через JSON.

## Подготовка SeaTable

Создайте таблицу, например `Tasks`. Колонка `Name` будет хранить номер заявки, а колонка `Task` будет хранить текст задачи.
Если хотите хранить дополнительные данные, добавьте колонки:

- `Name`
- `Task`
- `Created at`
- `Due date`
- `Files`
- `Source`
- `user`
- `Status`

Названия колонок должны совпадать с переменными в `.env`.

Пример включения дополнительных колонок:

```dotenv
SEATABLE_CREATED_AT_COLUMN=Created at
SEATABLE_DUE_DATE_COLUMN=Due date
SEATABLE_FILE_COLUMN=Files
SEATABLE_SOURCE_COLUMN=Source
SEATABLE_TELEGRAM_USER_COLUMN=user
SEATABLE_STATUS_COLUMN=Status
SEATABLE_DEFAULT_STATUS=New
```

## Установка

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Заполните `.env`:

```dotenv
TELEGRAM_BOT_TOKEN=...
SEATABLE_API_TOKEN=...
SEATABLE_SERVER_URL=https://cloud.seatable.io
SEATABLE_TABLE_NAME=Tasks
SEATABLE_REQUEST_NUMBER_COLUMN=Name
SEATABLE_TASK_COLUMN=Task
REQUEST_NUMBER_PREFIX=REQ
```

## Запуск

```bash
source .venv/bin/activate
python bot.py
```

После запуска напишите боту:

```text
/add Позвонить клиенту
```

Бот предложит кнопки срока:

- через неделю от текущей даты
- через две недели от текущей даты
- выбрать день месяца вручную
- без срока

При ручном выборе можно ввести день месяца, например `25`. Бот возьмёт ближайшее будущее число 25: в текущем месяце, если оно ещё не прошло, иначе в следующем подходящем месяце.

Со сроком:

```text
/add Позвонить клиенту | 2026-04-25
```

Также поддерживаются форматы `25.04.2026` и `25/04/2026`.

Или просто отправьте текст задачи, если `ADD_TASK_FROM_ANY_TEXT=true`.

## Меню

После `/start` бот показывает кнопки:

- `Добавить задачу`
- `Текущие задачи`
- `Помощь`

Текущие задачи также можно открыть командой:

```text
/tasks
```

Бот показывает последние строки из таблицы SeaTable. Если настроена колонка `SEATABLE_STATUS_COLUMN`, завершённые статусы из `TASK_DONE_STATUSES` скрываются.

## Файлы

Создайте в SeaTable колонку типа `File`, например `Files`, и укажите её в `.env`:

```dotenv
SEATABLE_FILE_COLUMN=Files
```

Теперь можно отправить боту документ или фото. Подпись к файлу станет текстом задачи:

```text
Договор с клиентом | 2026-04-25
```

Если подписи нет, бот использует имя файла как название задачи.

## Напоминания

Для задач со сроком бот ставит напоминание. По умолчанию он напомнит за 1 день до срока в 09:00 по часовому поясу `Asia/Yekaterinburg`.

```dotenv
REMINDER_ENABLED=true
REMINDER_DAYS_BEFORE=1
REMINDER_TIME=09:00
TIMEZONE=Asia/Yekaterinburg
REMINDERS_FILE=.task_reminders.json
```

Напоминания хранятся локально в `.task_reminders.json`, поэтому после перезапуска бот восстановит ещё не отправленные напоминания.

## Настройки

| Переменная | Описание |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Токен Telegram-бота от BotFather |
| `SEATABLE_API_TOKEN` | API token базы SeaTable |
| `SEATABLE_SERVER_URL` | Адрес SeaTable, например `https://cloud.seatable.io` |
| `SEATABLE_TABLE_NAME` | Название таблицы |
| `SEATABLE_REQUEST_NUMBER_COLUMN` | Колонка номера заявки |
| `SEATABLE_TASK_COLUMN` | Колонка для текста задачи |
| `REQUEST_NUMBER_PREFIX` | Префикс автогенерируемого номера заявки |
| `SEATABLE_CREATED_AT_COLUMN` | Опциональная колонка даты создания |
| `SEATABLE_DUE_DATE_COLUMN` | Опциональная колонка срока задачи |
| `SEATABLE_FILE_COLUMN` | Опциональная file-колонка для вложений |
| `SEATABLE_SOURCE_COLUMN` | Опциональная колонка источника |
| `SEATABLE_TELEGRAM_USER_COLUMN` | Опциональная колонка для ссылки на Telegram-аккаунт |
| `SEATABLE_STATUS_COLUMN` | Опциональная колонка статуса |
| `SEATABLE_DEFAULT_STATUS` | Значение статуса для новой задачи |
| `SEATABLE_APPLY_DEFAULT` | Применять дефолтные значения колонок SeaTable |
| `SEATABLE_EXTRA_FIELDS` | JSON объект с дополнительными полями |
| `ALLOWED_TELEGRAM_USER_IDS` | Список Telegram user ID через запятую |
| `ADMIN_TELEGRAM_USER_IDS` | Админы, которые одобряют заявки на доступ |
| `APPROVED_USERS_FILE` | Локальный файл со списком одобренных пользователей |
| `ADD_TASK_FROM_ANY_TEXT` | Добавлять задачу из любого текстового сообщения |
| `REMINDER_ENABLED` | Включить напоминания |
| `REMINDER_DAYS_BEFORE` | За сколько дней до срока напоминать |
| `REMINDER_TIME` | Время напоминания в формате `HH:MM` |
| `TIMEZONE` | Часовой пояс для напоминаний |
| `REMINDERS_FILE` | Локальный файл с состоянием напоминаний |
| `TASK_LIST_LIMIT` | Сколько задач показывать в меню |
| `TASK_DONE_STATUSES` | Статусы, которые считаются завершёнными |

Пример дополнительных полей:

```dotenv
SEATABLE_EXTRA_FIELDS={"Project":"Inbox","Priority":"Normal"}
```

## Как получить Telegram user ID

Можно временно оставить `ALLOWED_TELEGRAM_USER_IDS` пустым, написать боту и посмотреть ссылку на Telegram-аккаунт в колонке `user`, если включена `SEATABLE_TELEGRAM_USER_COLUMN=user`.

## Доступ к боту

Если `ADMIN_TELEGRAM_USER_IDS` пустой и `ALLOWED_TELEGRAM_USER_IDS` пустой, бот открыт для всех.

Чтобы включить заявки на доступ, укажите Telegram ID администратора:

```dotenv
ADMIN_TELEGRAM_USER_IDS=123456789
APPROVED_USERS_FILE=.approved_users.json
```

После этого новый пользователь при первом сообщении получит ответ, что заявка отправлена администратору. Администратор получит сообщение с кнопками `Одобрить` и `Отклонить`. Одобренные пользователи сохраняются в `.approved_users.json`.

## Деплой на Render

Бот работает через long polling, поэтому на Render его нужно запускать как `Background Worker`, а не как Web Service.

В проект добавлены:

- `render.yaml` — Blueprint для Render
- `runtime.txt` — версия Python для Render

Шаги:

1. Загрузите проект в GitHub.
2. Откройте Render Dashboard.
3. Создайте новый Blueprint из репозитория с этим проектом.
4. Render создаст worker `telegram-seatable-bot`.
5. Введите секретные переменные, которые помечены как `sync: false`:

```dotenv
TELEGRAM_BOT_TOKEN=...
SEATABLE_API_TOKEN=...
ADMIN_TELEGRAM_USER_IDS=...
```

6. Проверьте остальные переменные в Render, особенно названия колонок SeaTable.
7. Нажмите Deploy.

В `render.yaml` подключён persistent disk `/var/data`. Там хранятся:

```dotenv
APPROVED_USERS_FILE=/var/data/approved_users.json
REMINDERS_FILE=/var/data/task_reminders.json
```

Это нужно, чтобы одобренные пользователи и напоминания не пропадали после деплоя.

Важно: перед запуском на Render остановите локальный `python bot.py`. Один и тот же Telegram bot token не должен одновременно использоваться двумя polling-процессами.

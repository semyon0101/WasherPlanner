# Washing Machine Lab · monitor-v2

Автономный модуль оценивает ход программы по вибрации корпуса. Backend и бот получают готовые решения через HTTP. Для демонстрации достаточно Python и двух записей в data/. Брокер, Telegram и база бронирования не нужны.

В режиме MQTT можно включить [отправку статусов в WasherPlanner](BACKEND_INTEGRATION.md). По умолчанию она выключена. GET работает независимо, mock и replay не запускают отправитель.

## Быстрый старт

Откройте PowerShell в washer_monitor/. Используйте Python 3.11 x64. Команды установки выполняются один раз.

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-verified.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m python.washer_service --mock --port 8081 --data-dir runtime/mock
~~~

В другом окне из washer_monitor/ запросите список, затем одну машину и запустите клиент.

~~~powershell
$base = 'http://127.0.0.1:8081'
Invoke-RestMethod "$base/api/v1/washers" | ConvertTo-Json -Depth 4
Invoke-RestMethod "$base/api/v1/washers/1" | ConvertTo-Json -Depth 4
.\.venv\Scripts\python.exe client.py --base $base --once
~~~

Mock повторяет сценарий каждые 80 с. Через 60 с ожидается готовность уведомления, через 70 с — завершение. Остановите процесс через Ctrl+C. Для replay запустите одну команду и повторите запросы. Каждый ZIP содержит только raw_data.csv и packets.csv. Сервис восстанавливает пакеты и обрабатывает их с виртуальными часами. После конца записи HTTP остаётся доступен, телеметрия устаревает.

~~~powershell
.\.venv\Scripts\python.exe -m python.washer_service --replay data/beko-800.zip --speed 20 --port 8081 --data-dir runtime/r800
.\.venv\Scripts\python.exe -m python.washer_service --replay data/beko-1000.zip --speed 20 --port 8081 --data-dir runtime/r1000
~~~

Для наблюдения при ускорении запустите клиент с параметром --interval 0.25 вместо --once. На Linux используйте python3.11 -m venv .venv и .venv/bin/python. requirements.txt содержит диапазоны версий, requirements-demo.txt — минимум для mock и replay.

## Как получается состояние

MPU → Sensor ESP32 → ESP-NOW → Master ESP32 → MQTT → Python → FSM → REST API → Backend / Telegram-бот.

Sensor считывает три оси MPU по I²C с частотой 100 Гц, привязывает прерывание к GPIO27 и передаёт до 24 измерений в кадре. Master публикует кадр без преобразования. Формат и счётчики описаны в [WL v2](docs/PROTOCOL.md).

1. Физический уровень v1 в python/vibration.py проверяет непрерывность 512 отсчётов с шагом окна 100 отсчётов. После удаления среднего RMS характеризует интенсивность движения. Для БПФ применяется окно Ханна. Нормированная спектральная энтропия показывает, насколько мощность распределена между частотами. Согласованные гармоники позволяют оценить основную частоту и обороты (60 × Гц). При недостатке данных rpm равен null. Tracker различает UNKNOWN, REST, ACTIVE и SPIN. END_CANDIDATE используется в отдельном анализе v1.
2. Программный уровень v2 в python/program.py учитывает длительность движения, чередование пауз, признаки слива и устойчивого отжима. Этапы — unknown (недостаточно данных), idle (покой), starting (запуск), washing (стирка), rinsing (полоскание), spinning (отжим), completed (завершение). После подтверждения быстрого вращения в течение 40 с для завершения требуется 60 с покоя. См. [условия переходов и уведомления](docs/PROGRAM_FSM.md).
3. python/monitor.py следит за качеством и связью отдельно от стадии. По умолчанию через 5 с тишины online=false, status и stage становятся unknown, rpm пропадает. last_known_stage и last_update могут отражать прошлое. Даже при online=true пропуск или брак окна подавляет оценку. После длительного обрыва требуются новые свидетельства.

## Подключение оборудования

Скопируйте шаблоны один раз. Внесите настройки только в локальные копии. Укажите адрес и порт брокера, пользователя, пароль и одинаковую тему MQTT. В secrets.h также нужны Wi-Fi и MAC обеих плат. Сборка требует PlatformIO CLI и доступа к пакетам ESP32.

~~~powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path firmware/shared/secrets.h)) { Copy-Item firmware/shared/secrets.example.h firmware/shared/secrets.h }
pio run -d firmware/sensor -e esp32dev
pio run -d firmware/master -e esp32dev
.\.venv\Scripts\python.exe -m python.washer_service --map '1=66321211961860' --port 8080 --data-dir runtime/live
~~~

Замените пару на фактические номера. Для запуска с брокером держите процесс включённым. У каждого экземпляра свой постоянный каталог для state.json и ротируемых журналов. Параметры WASHER_API_TOKEN, WASHER_MQTT_CONFIG и WASHER_MQTT_TLS читаются из окружения процесса. Внешний доступ требует Bearer и защищённого транспорта. См. [эксплуатацию](docs/MONITOR.md) и [удалённый доступ](REMOTE_ACCESS.md).

## Интеграция и данные

- [Справочник всех полей и примеры JSON](docs/API_CONTRACT.md), [OpenAPI](docs/openapi.json), [памятка бота](BOT_GUIDE.md). В examples/ сохранены ответы mock, 800 и 1000. GET /api/v1/washers включает отключённые машины. GET /api/v1/washers/{washer_id} возвращает объект. Учитывайте X-Poll-Interval, обычно 5 с.
- Ответственный за backend сопоставляет постоянный положительный washer_id с записью бронирования. Для UUID заведите таблицу соответствий. В --map перечислите уникальные пары через запятую. При замене датчика меняется правая часть. Храните sensor_id строкой. Повторять обработку сигналов и FSM в backend не требуется.
- status=working при stage=unknown допустим, особенно при старте посреди программы. completed означает конец программы. Фактическое освобождение машины подтверждается отдельно. При ошибке HTTP актуальность неизвестна.
- client.py регистрирует задание в SQLite при online=true, data_quality=valid, status=working, stage=spinning и заполненных cycle_id и notification_due_at. Уникальность по (washer_id, cycle_id, kind) защищает от повторного опроса. Храните очередь постоянно, отдельно учитывайте успешную доставку и повторы после ошибок. Клиент сам сообщений не отправляет. При пропуске всего окна сигнал можно потерять.

## Проверка и ограничения

~~~powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m tools.check_partner_http .
.\.venv\Scripts\python.exe -m python.experiment_gui --simulate
~~~

В tests/ находятся 38 проверок. Тесты C++ могут пропускаться без Xtensa (PlatformIO в .local/build-core или в профиле пользователя). Два теста читают подготовленные ZIP, эталон первого окна 800 взят из исходного features.csv. Проверка HTTP параллельно запускает mock и оба replay на loopback. GUI служит для лабораторной записи. Для физического эксперимента запустите его без --simulate. Формат описан в [DATA_FORMAT](docs/DATA_FORMAT.md). Исследовательские скрипты в tools/ для исторических отчётов могут требовать полные локальные эксперименты и результаты v1, исключённые из поставки.

На одной Beko в опыте 800 об/мин (19 276 пакетов) наблюдались все семь этапов, включая восстановление после обрыва. В опыте 1000 об/мин (19 170 пакетов) нет подтверждённого начала. Оба потока дают один цикл, один момент уведомления и completed. Это ретроспективная проверка. Другие крепления, программы без быстрого отжима, длинные паузы и внешняя вибрация требуют независимой проверки. ETA и калиброванной вероятности нет. См. [ограничения](docs/MONITOR_LIMITATIONS.md) и [протокол испытания](docs/MONITOR_FIELD_PROTOCOL.md).

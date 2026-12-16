# Отправка показаний в WasherPlanner

Контракт проверен по исходникам WasherPlanner `ce75680` относительно `88c4f04`. База отправителя — `a320eae`. Старый API может вернуть 422 и остановить отправитель до перезапуска.

Sensor ESP32 → ESP-NOW → Master → MQTT → Fleet → FFT → Program → Machine.snapshot. Снимок доступен независимо через GET монитора и через фоновую отправку POST → FastAPI → SQLAlchemy → PostgreSQL → GET /api/v1/washers/{washer_id} с JWT пользователя. Telegram-клиент ожидается по README.md командного проекта. В изученной версии есть авторизация через Telegram, кода самого бота нет.

## Контракт

~~~http
POST /api/v1/sensors/aabbccddeeff/readings HTTP/1.1
Host: washer.example.invalid
Content-Type: application/json
X-ESP-Api-Key: <общий ключ прототипа>

{"operating_status":"washing","measured_at":"2026-12-09T12:33:33.500Z"}
~~~

Оба поля обязательны, дополнительных полей нет. Время ISO 8601 с зоной приводится к UTC. В проекте backend см. backend/app/api/v1/router.py 14–22, endpoints/sensors.py 12–34 в той же папке, backend/app/schemas/washer.py 25–94, models/washer.py 15–47 и core/security.py 33–37 относительно backend/app.

| status / stage при online и valid | operating_status | Значение |
|---|---|---|
| idle / idle | idle | Покой |
| working / starting | starting | Запуск |
| working / washing | washing | Стирка |
| working / rinsing | rinsing | Полоскание |
| working / spinning | spinning | Отжим, в том числе промежуточный |
| completed / completed | completed | FSM подтвердила завершение |
| working / unknown | working_unknown | Работа подтверждена, этап неизвестен |

При status=unknown, несогласованных полях, offline, waiting, gap, invalid или отсутствии last_update отправитель прекращает POST, включая heartbeat. Значение unknown по сети не передаётся. Устаревание последнего показания определяет backend. Перечень допустимых значений задан в backend/app/models/washer.py и backend/alembic/versions/0006_expand_washer_operating_status.py.

Физические UNKNOWN, REST, ACTIVE, SPIN и аналитический END_CANDIDATE напрямую не отправляются. Источник решения — python/monitor.py 109–119 и python/program.py 56–124. rpm, confidence, cycle_started_at, stage_started_at, last_known_stage, cycle_id и notification_due_at остаются в GET. Сырые данные не передаются.

measured_at = last_update последнего принятого пакета при valid, в UTC с миллисекундами. Это оценка времени последнего отсчёта по часам устройства с привязкой к хосту (python/monitor.py 61–106, python/acquisition.py 38–46). Она может быть позже последнего FFT-окна. Время перехода FSM, отправки и приёма HTTP не подставляется. Синхронизируйте часы хоста и backend. Возраст первой очереди после холодного старта точно неизвестен.

Backend блокирует строку по device_id и сохраняет только последнюю пару operating_status и running_updated_at. Ответ 204 без тела означает также пропуск равной или более старой метки. Отдельного предела возраста при записи и лимита частоты в этом маршруте не обнаружено. При чтении sensor_data_stale истинен при null или возрасте от WASHER_SENSOR_STALE_AFTER_SECONDS (300 с по умолчанию). До истечения порога старое значение может выглядеть свежим. Бронь зависит от is_available и правил расписания. См. backend/app/services/sensor_service.py 11–38, repositories/washer_repository.py 46–53, core/config.py 28–29, services/booking_service.py 84–94,216 относительно backend/app и backend/tests/test_catalog_management.py 102–181.

## Идентификаторы и ввод в эксплуатацию

1. Уточните у администратора HTTPS-адрес без пути, поддержку семи статусов и применение миграций по 0006 включительно, общий ESP_API_KEY и порог устаревания. Доступ к ключу позволяет писать от имени любой привязанной платы. Храните его отдельно от JWT, MQTT и WASHER_API_TOKEN.
2. Сверьте номер машины и заводской MAC **Sensor**. Администратор с JWT привязывает уникальный MAC через PATCH /api/v1/washers/{washer_id} с телом {"device_id":"aabbccddeeff"} и проверяет GET /api/v1/washers/{washer_id}/sensor. Смена или снятие привязки сбрасывает статус в idle с пустым временем, конфликт даёт 409. См. backend/app/api/v1/endpoints/washer.py 19–30,53–57 и backend/app/services/washer_service.py 43–64. Сам отправитель не может проверить серверную привязку общим ключом.
3. --map задаёт локальный номер → десятичный sensor_id. WASHER_BACKEND_DEVICES перечисляет разрешённые локальные номера → MAC через запятую. В URL идёт только MAC из 12 hex-символов. Для ESP.getEfuseMac() проверяются шесть байтов sensor_id в little-endian (firmware/sensor/src/main.cpp 272). Дубли, несовпадения и неизвестные номера отключают всю отправку с ошибкой. Пример для двух устройств — 1=aabbccddeeff,2=010000000000 при --map "1=281401388481450,2=1". Используйте фактические пары. При смене машины берите новый каталог состояния.
4. После согласования доступа запустите из washer_monitor с настроенным MQTT-файлом. Параметры POST читаются только из окружения процесса. Значения в .env.example служат подсказкой. Нужен Python 3.11 с зависимостями README. Новых пакетов нет.

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$env:WASHER_MQTT_CONFIG = '.\.env'
$env:WASHER_BACKEND_URL = Read-Host 'HTTPS origin'
$env:WASHER_BACKEND_DEVICES = Read-Host 'washer=MAC'
$map = Read-Host 'washer=sensor_id'
$env:WASHER_BACKEND_KEY = [Net.NetworkCredential]::new('',(Read-Host 'ESP key' -AsSecureString)).Password
$env:WASHER_BACKEND_HEARTBEAT = '60'
$env:WASHER_BACKEND_TIMEOUT = '3'
$env:WASHER_BACKEND_ENABLED = '1'
try {
    & $py -m python.washer_service --map $map --port 8081 --data-dir runtime/live
} finally {
    $env:WASHER_BACKEND_ENABLED = '0'
    Remove-Item Env:WASHER_BACKEND_KEY -ErrorAction SilentlyContinue
}
~~~

После запуска проверьте 204 в runtime/live/monitor.log и с администратором сверьте running_updated_at, operating_status и sensor_data_stale нужной машины через GET backend. Чтобы отключить POST, остановите Ctrl+C и перезапустите без WASHER_BACKEND_ENABLED=1. Обычный HTTP разрешён только на 127.0.0.1 и ::1. Проверка TLS штатная, перенаправления не выполняются.

## Доставка и отказы

Один поток на настроенный датчик читает снимок под Fleet.lock, освобождает блокировку до HTTP и ждёт 250 мс после итерации. Это исключает сетевое ожидание в MQTT, повторную обработку FFT и отдельный сервис для опроса GET. При медленном ответе краткий промежуточный переход может быть пропущен. Очереди истории нет.

Первый достоверный результат, восстановление после замеченного пропуска и смена передаваемого статуса отправляются сразу при следующем чтении. Для того же состояния нужна новая метка через 60 с измерений (настройка от 1 с, выбирайте существенно меньше порога backend). Около 60 запросов в час на машину, 600 на десять плюс переходы и восстановления. При обрыве MQTT, смене boot и долгом перерыве Fleet сбрасывает поток, после перезапуска ждёт новых данных (python/monitor.py 21–89,146–153). Последнее значение задним числом не транслируется.

* Сетевой сбой, 408, 429 или 5xx — повтор с актуальным снимком после 1, 3, 10 с по монотонным часам. Затем только более новые измерения раз в 30 с до успеха. Возможен повтор после утраты ответа. Гарантии однократной доставки нет.
* 400 — проверьте часы, 401 — ключ, 404 — привязку и URL, 422 — формат, статус и зону времени. Эти и прочие неожиданные ответы останавливают отправку устройства до перезапуска. GET продолжает работать.
* Тайм-аут сокета по умолчанию 3 с (больше 0, максимум 30). DNS и суммарный запрос могут длиться дольше. При остановке общий срок ожидания потоков 4 с, после него незаконченный запрос может прерваться.

## Уведомления и вопросы команде

В GET поле называется notification_due_at. После подтверждения быстрого вращения от 500 об/мин в течение 15 с FSM фиксирует spinning. Для сигнала нужны длительный быстрый отжим (40 с счётчика), ранее замеченный слив, задержка от начала этапа (150 с по умолчанию) и свободная защёлка notified. Для completed нужен ещё покой 60 с. Промежуточный отжим тоже может удовлетворить условиям. См. python/program.py 25–40,66–71,100–121, client.py 22–39. SQLite клиента исключает повторное задание по машине, циклу и типу.

Статус completed отражает подтверждённое FSM завершение. Он не заменяет предварительное уведомление. Backend хранит только последнее состояние, поэтому при редком опросе можно пропустить completed. Дополнительные поля не отправляются.

## Безопасная проверка

~~~powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m unittest discover -s tests -p test_backend.py -v
& $py -m unittest discover -s tests -v
& $py -m python.washer_service --mock --port 8081 --data-dir runtime/mock
~~~

В другом окне для локального GET без токена выполните следующие команды. При установленном WASHER_API_TOKEN добавьте заголовок Authorization Bearer.

~~~powershell
Invoke-RestMethod http://127.0.0.1:8081/api/v1/washers
Invoke-RestMethod http://127.0.0.1:8081/api/v1/washers/1
~~~

CLI --mock и --replay никогда не запускают POST. Тесты отправляют запросы только на временный loopback-сервер. Проверка с развёрнутым WasherPlanner остаётся отдельным этапом.

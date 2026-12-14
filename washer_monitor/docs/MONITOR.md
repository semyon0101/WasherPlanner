# Запуск и эксплуатация monitor-v2

В текущем проекте запустите в каждом новом PowerShell сначала этот блок. На другом устройстве перейдите в каталог проекта и используйте его виртуальное окружение Python 3.11. Сервис не требует Qt в рабочем процессе. Для всего комплекса и тестов используйте проверенные зависимости из requirements-verified.txt.

```powershell
$py = ".\.venv\Scripts\python.exe"
$env:MPLCONFIGDIR = "$pwd\.local\mpl"
```

Живой сервис. Читает существующий .env через python.config. Сразу подключается к MQTT и переподключается с задержкой 1–30 с. Остановка Ctrl+C. Дополнительные машины указываются через запятую в --map. Бинарные пакеты проходят существующую проверку заголовка WL v2. Retained MQTT игнорируются. Защита от дубликатов, прежнего boot и устаревших пакетов ведётся по каждому Sensor.

```powershell
& $py -m python.washer_service --map '1=66321211961860' --timeout 5 --update 1 --poll 5 --notice-delay 150
```

Для полевого сеанса с автоматической записью исходных данных:

```powershell
& $py -m python.washer_service --record field_sessions
```

Создаётся отдельный каталог Session со стандартными CSV. Полевая запись требует места на диске (ориентир — размер папки предыдущего цикла с запасом). Без --record записываются только журнал с ротацией и состояние. Запускайте один экземпляр на каталог --data-dir. Он должен быть доступен для записи. Атомарный state.json восстанавливает идентификаторы открытых циклов и защиту от повторного уведомления. После перезапуска сервис ждёт нового потока. Сохраните каталог при переносе машины. Запуск второго экземпляра на другом порту требует отдельного каталога. Потеря state.json лишает сервис истории циклов.

Экспериментальный GUI:

```powershell
& $py -m python.experiment_gui
```

Mock API и ускоренный replay — два альтернативных запуска. В каждом случае проверяйте API во втором PowerShell. Replay принимает распакованный каталог или ZIP с raw_data.csv и packets.csv, использует записанные моменты получения и виртуальные часы. В режиме 10× 178 с записи занимают около 18 с. После EOF сервис остаётся доступен, данные устаревают. Режимы не читают и не перезаписывают состояние реальной машины.

```powershell
& $py -m python.washer_service --mock --port 8081 --data-dir runtime/mock
```

```powershell
& $py -m python.washer_service --replay data/beko-800.zip --speed 10 --port 8081 --data-dir runtime/replay
```

Проверка API (для mock/replay замените 8080 на 8081) и просмотр журнала:

```powershell
$base = 'http://127.0.0.1:8080/api/v1/washers'
Invoke-RestMethod $base | ConvertTo-Json -Depth 4
Invoke-RestMethod "$base/1" | ConvertTo-Json -Depth 4
Get-Content .\runtime\monitor.log -Tail 40 -Wait
```

Путь к MQTT-конфигурации задаётся WASHER_MQTT_CONFIG. Для TLS MQTT при подтверждённых брокером CA и защищённом порту задайте WASHER_MQTT_TLS=1. Для API передайте секрет через WASHER_API_TOKEN и используйте заголовок Authorization. Для удалённой разработки предпочтителен защищённый туннель к loopback. Ничего публиковать для mock не требуется.

```powershell
$headers = @{ Authorization = "Bearer $env:WASHER_API_TOKEN" }
Invoke-RestMethod "$base/1" -Headers $headers
```
См. [тесты и демонстрации](../README.md).

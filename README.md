# Cisco ACI L3Out External EPG Subnet Sync

**Languages / Мови / Языки:** [English](#english) | [Українська](#українська) | [Русский](#русский)

---

## English

A Python script for inspecting, exporting, and synchronizing prefixes (`l3extSubnet`) in an **External EPG** of an existing **L3Out** in Cisco ACI via the APIC REST API.

### Key Features

1. **Inspect Current Prefixes as a Table (`--list-only` / `-l`):**
   * Fetches existing `l3extSubnet` objects under `uni/tn-<tenant>/out-<l3out>/instP-<ext_epg>`.
   * Normalizes CIDRs and prints a formatted ASCII table (`#`, `Prefix (CIDR)`, `Scope`, `DN`) to both the console and the log file.
2. **Export Current Prefixes to CSV or YAML (`--export-csv`, `--export-yaml`):**
   * Exports current APIC prefixes to a CSV file (`prefix,scope,dn`) and/or a YAML file (`prefixes` list with `prefix`, `scope`, `dn`), suitable for backups or reuse.
3. **Load Desired Prefixes from CSV or YAML (`-f` / `--file`):**
   * Supports `.csv` (columns `prefix` or `cidr`, optional `scope`) and `.yaml`/`.yml` (list of strings or dicts with `prefix`/`cidr` and optional `scope`).
   * Validates CIDR notation strictly using `ipaddress.ip_network(..., strict=True)`.
4. **State Comparison (`diff`), Creation, and `scope` Updates:**
   * `+` — creates new prefixes (`POST`, logged as `[APPLIED] <CIDR> (scope=<scope>)`).
   * `~` — updates `scope` for existing prefixes (`POST`, logged as `[UPDATED] <CIDR> (scope: <old_scope> -> <new_scope>)`).
   * `-` — identifies extra prefixes present in APIC that are missing from the input file.
5. **Safe Deletion of Extra Prefixes (`--prune`, `--yes` / `-y`):**
   * Deletion (`DELETE`) runs only when `--prune` is explicitly passed.
   * Prompts for interactive confirmation (`yes`/`y`) unless `--yes` or `--dry-run` is specified. In non-interactive mode without `--yes`, deletion is aborted.
   * Entries with host bits set are excluded from `current` and are never deleted by `--prune`.
6. **Handling & Cleanup of Entries with Host Bits Set (`--prune-host-bits`):**
   * Automatically detects `l3extSubnet` objects in APIC with host bits set (e.g., `10.173.129.226/30`), logs them in a single `[HOST-BITS]` block (showing original IP, canonical network, `scope`, and `dn`), and continues without crashing.
   * Use `--prune-host-bits` (standalone or with `-f`) to explicitly delete those entries (supports `--dry-run` and `--yes`).
7. **Dry-Run Mode (`--dry-run`):**
   * Displays the current subnet table, `diff` summary, and planned `POST`/`DELETE` requests without modifying APIC.
8. **Post-Change `faultInst` Verification (`--fault-wait`, `--fail-on-fault`):**
   * Waits for the configured interval after mutations (`POST`/`DELETE`) and queries active `faultInst` objects under the External EPG and L3Out.
   * Exits with status code `1` if `--fail-on-fault` is set and any faults are detected.
9. **Report Logging (`--log-file`, `--no-log-file`) & Proxy Bypass (`--no-proxy`):**
   * Writes execution metadata, the current prefix table, `diff`, operation results, detected `faultInst` items, and final summary to a log file (default: `aci_l3out_sync.log`).
   * Use `--no-proxy` to ignore system and environment proxy settings when connecting to APIC.

### Requirements & Installation

* Python 3.10+
* Dependencies:
```bash
pip install requests pyyaml urllib3
```

### Configuration

Set APIC connection variables and verify the target object constants at the top:

*  APIC_HOST="https://apic.example.com"
*  APIC_USER="admin"
*  APIC_PASS="your_password"
* `TENANT` — ACI Tenant name.
* `L3OUT` — Target L3Out name.
* `EXT_EPG` — External EPG (`l3extInstP`) name.
* `DEFAULT_SCOPE` — Default subnet scope (e.g., `export-rtctrl` for route export or `import-security` for traffic classification).

### Input File Formats

#### Example `prefixes.csv`
```csv
prefix,scope,description
10.100.10.0/24,export-rtctrl,Transit subnet A
10.100.20.0/24,,Uses default scope
10.100.30.0/24,export-rtctrl,Transit subnet B
```

#### Example `prefixes.yaml`
```yaml
prefixes:
  - prefix: 10.100.10.0/24
    scope: export-rtctrl
  - prefix: 10.100.20.0/24
```

### Usage Examples

1. **Print a table of current subnets from APIC (bypassing proxy):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --list-only --no-proxy
```

2. **Export current subnets to CSV and YAML:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --list-only --export-csv current_subnets.csv --export-yaml current_subnets.yaml
```

3. **Preview changes in `--dry-run` mode (including `--prune`):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --dry-run --prune
```

4. **Backup current subnets to YAML and apply additions/updates without deleting extra prefixes:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.csv --export-yaml backup.yaml
```

5. **Full sync with deletion of extra prefixes and interactive confirmation:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --prune
```

6. **Delete only `l3extSubnet` entries that have host bits set (preview first, then apply):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --prune-host-bits --dry-run
python3 aci_l3out_subnet_sync_script_v2.py --prune-host-bits --yes
```

7. **CI/CD non-interactive run with fault verification:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --prune --yes --fail-on-fault --fault-wait 3 --log-file logs/sync.log
```

### CLI Arguments

| Flag | Description | Default |
| :--- | :--- | :--- |
| `-f`, `--file` | Path to `.csv`, `.yaml`, or `.yml` file with desired prefixes | Required unless `--list-only` or `--prune-host-bits` |
| `-l`, `--list-only` | Only fetch and print the table of current subnets from APIC | `false` |
| `--export-csv` | Export current APIC prefixes to the specified CSV file | None |
| `--export-yaml` | Export current APIC prefixes to the specified YAML file | None |
| `--dry-run` | Show `diff` and planned requests without modifying APIC | `false` |
| `--prune` | Delete prefixes from APIC that are missing from the input file | `false` |
| `--prune-host-bits` | Delete `l3extSubnet` entries in APIC that have host bits set | `false` |
| `-y`, `--yes` | Skip interactive confirmation when using `--prune` or `--prune-host-bits` | `false` |
| `--scope` | Default `scope` for entries without an explicit `scope` | `export-rtctrl` |
| `--log-file` | Path to the report log file | `aci_l3out_sync.log` |
| `--no-log-file` | Disable writing the report to a log file | `false` |
| `--fault-wait` | Seconds to wait before checking `faultInst` after changes | `2.0` |
| `--fail-on-fault` | Exit with code `1` if `faultInst` entries are found after changes | `false` |
| `--no-proxy` | Bypass system and environment proxy settings when connecting to APIC | `false` |

### Cisco ACI Notes

* In Cisco ACI, `import-security` and `export-rtctrl` should not be enabled together on the same `l3extSubnet`.
* For transit routing between L3Outs, verify that contracts are configured between the corresponding External EPGs.
* TLS certificate verification (`session.verify = False`) is disabled for convenience with self-signed APIC certificates; configure a trusted CA bundle in production environments.

---

## Українська

Python-скрипт для перегляду, експорту та синхронізації префіксів (`l3extSubnet`) у **External EPG** наявного **L3Out** у Cisco ACI через APIC REST API.

### Основні можливості

1. **Перегляд поточних префіксів у вигляді таблиці (`--list-only` / `-l`):**
   * Зчитує поточні об'єкти `l3extSubnet` за шляхом `uni/tn-<tenant>/out-<l3out>/instP-<ext_epg>`.
   * Нормалізує CIDR та виводить відформатовану таблицю (`#`, `Prefix (CIDR)`, `Scope`, `DN`) у консоль і лог-файл.
2. **Експорт поточних префіксів у CSV або YAML (`--export-csv`, `--export-yaml`):**
   * Зберігає поточні префікси з APIC у CSV-файл (`prefix,scope,dn`) та/або YAML-файл (список `prefixes` із полями `prefix`, `scope`, `dn`), що зручно для резервного копіювання чи повторного використання.
3. **Завантаження цільових префіксів із CSV або YAML (`-f` / `--file`):**
   * Підтримує `.csv` (стовпці `prefix` або `cidr`, опціонально `scope`) та `.yaml`/`.yml` (список рядків або словників із `prefix`/`cidr` та опціональним `scope`).
   * Перевіряє коректність CIDR за допомогою `ipaddress.ip_network(..., strict=True)`.
4. **Звірка стану (`diff`), додавання та оновлення `scope`:**
   * `+` — додавання нових префіксів (`POST`, логується як `[APPLIED] <CIDR> (scope=<scope>)`).
   * `~` — оновлення `scope` для наявних префіксів (`POST`, логується як `[UPDATED] <CIDR> (scope: <old_scope> -> <new_scope>)`).
   * `-` — виявлення зайвих префіксів в APIC, яких немає у вхідному файлі.
5. **Безпечне видалення зайвих префіксів (`--prune`, `--yes` / `-y`):**
   * Видалення (`DELETE`) виконується лише за наявності прапорця `--prune`.
   * Запитує інтерактивне підтвердження (`yes`/`y`), якщо не передано `--yes` або `--dry-run`. У неінтерактивному режимі без `--yes` видалення скасовується.
   * Записи з встановленими бітами хоста не потрапляють до `current` і випадково не видаляються прапорцем `--prune`.
6. **Обробка та очищення записів із бітами хоста (`--prune-host-bits`):**
   * Автоматично виявляє об'єкти `l3extSubnet` в APIC із встановленими бітами хоста (наприклад, `10.173.129.226/30`), виводить їх єдиним блоком `[HOST-BITS]` (вихідний IP, канонічна мережа, `scope`, `dn`) і продовжує роботу без падіння.
   * Прапорець `--prune-host-bits` (окремо або разом із `-f`) дозволяє явно видалити такі записи (підтримує `--dry-run` і `--yes`).
7. **Режим `--dry-run`:**
   * Показує таблицю поточних мереж, зведення `diff` та заплановані запити `POST`/`DELETE` без внесення змін до APIC.
8. **Перевірка `faultInst` після змін (`--fault-wait`, `--fail-on-fault`):**
   * Очікує вказану кількість секунд після змін (`POST`/`DELETE`) та перевіряє наявність активних `faultInst` під External EPG і L3Out.
   * Завершує роботу з кодом `1`, якщо задано `--fail-on-fault` і виявлено `faultInst`.
9. **Логування звітів (`--log-file`, `--no-log-file`) та обхід проксі (`--no-proxy`):**
   * Записує параметри запуску, таблицю поточних мереж, `diff`, результати операцій, знайдені `faultInst` та підсумковий статус у лог-файл (за замовчуванням `aci_l3out_sync.log`).
   * Прапорець `--no-proxy` ігнорує системні налаштування проксі та змінні середовища під час підключення до APIC.

### Вимоги та встановлення

* Python 3.10+
* Залежності:
```bash
pip install requests pyyaml urllib3
```

### Налаштування перед запуском

Задайте змінні для підключення до APIC і перевірте константи на початку:

*  APIC_HOST="https://apic.example.com"
*  APIC_USER="admin"
*  APIC_PASS="your_password"
* `TENANT` — ім'я Tenant в ACI.
* `L3OUT` — ім'я цільового L3Out.
* `EXT_EPG` — ім'я External EPG (`l3extInstP`).
* `DEFAULT_SCOPE` — `scope` за замовчуванням (наприклад, `export-rtctrl` для експорту маршрутів назовні через L3Out або `import-security` для класифікації вхідного трафіку).

### Формати вхідних файлів

#### Приклад `prefixes.csv`
```csv
prefix,scope,description
10.100.10.0/24,export-rtctrl,Transit subnet A
10.100.20.0/24,,Uses default scope
10.100.30.0/24,export-rtctrl,Transit subnet B
```

#### Приклад `prefixes.yaml`
```yaml
prefixes:
  - prefix: 10.100.10.0/24
    scope: export-rtctrl
  - prefix: 10.100.20.0/24
```

### Приклади використання

1. **Вивести таблицю поточних мереж із APIC (в обхід проксі):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --list-only --no-proxy
```

2. **Експортувати поточні мережі у CSV та YAML:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --list-only --export-csv current_subnets.csv --export-yaml current_subnets.yaml
```

3. **Перевірити зміни у режимі `--dry-run` (разом із запланованим `--prune`):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --dry-run --prune
```

4. **Зробити бекап у YAML та застосувати додавання/оновлення без видалення зайвих префіксів:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.csv --export-yaml backup.yaml
```

5. **Повна синхронізація з видаленням зайвих префіксів та інтерактивним підтвердженням:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --prune
```

6. **Видалити лише записи `l3extSubnet` із встановленими бітами хоста (спочатку перегляд, потім застосування):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --prune-host-bits --dry-run
python3 aci_l3out_subnet_sync_script_v2.py --prune-host-bits --yes
```

7. **Запуск в автоматизації / CI/CD без інтерактивного запиту та з перевіркою fault:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --prune --yes --fail-on-fault --fault-wait 3 --log-file logs/sync.log
```

### Аргументи командного рядка

| Прапорець | Опис | За замовчуванням |
| :--- | :--- | :--- |
| `-f`, `--file` | Шлях до `.csv`, `.yaml` або `.yml` файлу з цільовими префіксами | Обов'язковий, якщо не задано `--list-only` або `--prune-host-bits` |
| `-l`, `--list-only` | Лише вивести таблицю поточних префіксів із APIC | `false` |
| `--export-csv` | Експортувати поточні префікси з APIC у вказаний CSV-файл | Не задано |
| `--export-yaml` | Експортувати поточні префікси з APIC у вказаний YAML-файл | Не задано |
| `--dry-run` | Показати `diff` і запити без надсилання змін до APIC | `false` |
| `--prune` | Видаляти префікси з APIC, яких немає у вхідному файлі | `false` |
| `--prune-host-bits` | Видаляти записи `l3extSubnet` в APIC із встановленими бітами хоста | `false` |
| `-y`, `--yes` | Пропустити інтерактивне підтвердження під час `--prune` або `--prune-host-bits` | `false` |
| `--scope` | Значення `scope` за замовчуванням для префіксів без явного `scope` | `export-rtctrl` |
| `--log-file` | Шлях до лог-файлу звіту | `aci_l3out_sync.log` |
| `--no-log-file` | Не записувати звіт у лог-файл | `false` |
| `--fault-wait` | Пауза (сек.) перед перевіркою `faultInst` після змін | `2.0` |
| `--fail-on-fault` | Завершити з кодом `1`, якщо знайдено `faultInst` після змін | `false` |
| `--no-proxy` | Ігнорувати системні налаштування проксі та змінні середовища під час підключення до APIC | `false` |

### Примітки щодо Cisco ACI

* У Cisco ACI `import-security` та `export-rtctrl` не слід задавати одночасно на одному й тому самому `l3extSubnet`.
* Для транзитної маршрутизації між L3Out переконайтеся, що налаштовані відповідні контракти між External EPG.
* У скрипті вимкнено перевірку TLS-сертифіката (`session.verify = False`) для зручності роботи із self-signed сертифікатами APIC; у production-середовищі рекомендується вказати шлях до корпоративного CA bundle.

---

## Русский

Скрипт на Python для просмотра, экспорта и синхронизации префиксов (`l3extSubnet`) в **External EPG** существующего **L3Out** в Cisco ACI через APIC REST API.

### Основные возможности

1. **Просмотр текущих префиксов в виде таблицы (`--list-only` / `-l`):**
   * Вычитывает текущие объекты `l3extSubnet` по пути `uni/tn-<tenant>/out-<l3out>/instP-<ext_epg>`.
   * Нормализует CIDR и выводит отформатированную таблицу (`#`, `Prefix (CIDR)`, `Scope`, `DN`) в консоль и лог-файл.
2. **Экспорт текущих префиксов в CSV или YAML (`--export-csv`, `--export-yaml`):**
   * Сохраняет текущие префиксы из APIC в CSV-файл (`prefix,scope,dn`) и/или YAML-файл (список `prefixes` с полями `prefix`, `scope`, `dn`), что удобно для резервного копирования или повторного использования.
3. **Загрузка целевых префиксов из CSV или YAML (`-f` / `--file`):**
   * Поддерживает `.csv` (колонки `prefix` или `cidr`, опционально `scope`) и `.yaml`/`.yml` (список строк или словарей с `prefix`/`cidr` и опциональным `scope`).
   * Проверяет корректность CIDR с помощью `ipaddress.ip_network(..., strict=True)`.
4. **Сверка состояния (`diff`), добавление и обновление `scope`:**
   * `+` — добавление новых префиксов (`POST`, логируется как `[APPLIED] <CIDR> (scope=<scope>)`).
   * `~` — обновление `scope` у существующих префиксов (`POST`, логируется как `[UPDATED] <CIDR> (scope: <old_scope> -> <new_scope>)`).
   * `-` — выявление лишних префиксов в APIC, отсутствующих во входном файле.
5. **Безопасное удаление лишних префиксов (`--prune`, `--yes` / `-y`):**
   * Удаление (`DELETE`) выполняется только при переданном флаге `--prune`.
   * При запуске без `--yes` и без `--dry-run` запрашивает интерактивное подтверждение (`yes`/`y`). В неинтерактивном режиме без `--yes` удаление отменяется.
   * Записи с установленными битами хоста не попадают в `current` и случайно не удаляются при запуске с `--prune`.
6. **Обработка и очистка записей с битами хоста (`--prune-host-bits`):**
   * Автоматически выявляет объекты `l3extSubnet` в APIC с установленными битами хоста (например, `10.173.129.226/30`), выводит их единым блоком `[HOST-BITS]` (исходный IP, каноническая сеть, `scope`, `dn`) и продолжает работу без падения.
   * Флаг `--prune-host-bits` (отдельно или вместе с `-f`) позволяет явно удалить такие записи (поддерживает `--dry-run` и `--yes`).
7. **Режим `--dry-run`:**
   * Показывает таблицу текущих сетей, сводку `diff` и планируемые запросы `POST`/`DELETE` без изменения конфигурации в APIC.
8. **Проверка `faultInst` после изменений (`--fault-wait`, `--fail-on-fault`):**
   * После применения изменений (`POST`/`DELETE`) ожидает заданное число секунд и проверяет наличие активных `faultInst` под External EPG и L3Out.
   * При флаге `--fail-on-fault` завершает работу с кодом `1`, если обнаружены `faultInst`.
9. **Логирование отчётов (`--log-file`, `--no-log-file`) и обход прокси (`--no-proxy`):**
   * Записывает параметры запуска, таблицу текущих сетей, `diff`, результаты операций, найденные `faultInst` и итоговый статус в лог-файл (по умолчанию `aci_l3out_sync.log`).
   * Флаг `--no-proxy` игнорирует системные настройки прокси и переменные окружения при подключении к APIC.

### Требования и установка

* Python 3.10+
* Зависимости:
```bash
pip install requests pyyaml urllib3
```

### Настройка перед запуском

Перед запуском задайте переменные для подключения к APIC и проверьте константы в начале скрипта:

*  APIC_HOST="https://apic.example.com"
*  APIC_USER="admin"
*  APIC_PASS="your_password"
* `TENANT` — имя Tenant в ACI.
* `L3OUT` — имя целевого L3Out.
* `EXT_EPG` — имя External EPG (`l3extInstP`).
* `DEFAULT_SCOPE` — `scope` по умолчанию (например, `export-rtctrl` для экспорта маршрутов наружу через L3Out или `import-security` для классификации входящего трафика).

### Форматы входных файлов

#### Пример `prefixes.csv`
```csv
prefix,scope,description
10.100.10.0/24,export-rtctrl,Transit subnet A
10.100.20.0/24,,Uses default scope
10.100.30.0/24,export-rtctrl,Transit subnet B
```

#### Пример `prefixes.yaml`
```yaml
prefixes:
  - prefix: 10.100.10.0/24
    scope: export-rtctrl
  - prefix: 10.100.20.0/24
```

### Примеры использования

1. **Вывести таблицу текущих сетей из APIC (в обход прокси):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --list-only --no-proxy
```

2. **Экспортировать текущие сети в CSV и YAML:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --list-only --export-csv current_subnets.csv --export-yaml current_subnets.yaml
```

3. **Проверить изменения в режиме `--dry-run` (с планируемым `--prune`):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --dry-run --prune
```

4. **Сделать бэкап в YAML и применить добавления/обновления без удаления лишних префиксов:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.csv --export-yaml backup.yaml
```

5. **Полная синхронизация с удалением лишних префиксов и интерактивным подтверждением:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --prune
```

6. **Удалить только записи `l3extSubnet` с установленными битами хоста (сначала предпросмотр, затем удаление):**
```bash
python3 aci_l3out_subnet_sync_script_v2.py --prune-host-bits --dry-run
python3 aci_l3out_subnet_sync_script_v2.py --prune-host-bits --yes
```

7. **Запуск в автоматизации / CI/CD без интерактивного запроса и с проверкой fault:**
```bash
python3 aci_l3out_subnet_sync_script_v2.py -f prefixes.yaml --prune --yes --fail-on-fault --fault-wait 3 --log-file logs/sync.log
```

### Аргументы командной строки

| Флаг | Описание | По умолчанию |
| :--- | :--- | :--- |
| `-f`, `--file` | Путь к `.csv`, `.yaml` или `.yml` файлу с целевыми префиксами | Обязателен, если не задан `--list-only` или `--prune-host-bits` |
| `-l`, `--list-only` | Только вывести таблицу текущих префиксов из APIC | `false` |
| `--export-csv` | Экспортировать текущие префиксы из APIC в указанный CSV-файл | Не задан |
| `--export-yaml` | Экспортировать текущие префиксы из APIC в указанный YAML-файл | Не задан |
| `--dry-run` | Показать `diff` и запросы без отправки изменений в APIC | `false` |
| `--prune` | Удалять префиксы из APIC, которых нет во входном файле | `false` |
| `--prune-host-bits` | Удалять записи `l3extSubnet` в APIC с установленными битами хоста | `false` |
| `-y`, `--yes` | Пропустить интерактивное подтверждение при `--prune` или `--prune-host-bits` | `false` |
| `--scope` | Значение `scope` по умолчанию для префиксов без явного `scope` | `export-rtctrl` |
| `--log-file` | Путь к лог-файлу отчёта | `aci_l3out_sync.log` |
| `--no-log-file` | Не записывать отчёт в лог-файл | `false` |
| `--fault-wait` | Пауза (сек.) перед проверкой `faultInst` после изменений | `2.0` |
| `--fail-on-fault` | Завершить с кодом `1`, если найдены `faultInst` после изменений | `false` |
| `--no-proxy` | Игнорировать системные настройки прокси и переменные окружения при подключении к APIC | `false` |

### Примечания по Cisco ACI

* В Cisco ACI `import-security` и `export-rtctrl` не следует задавать одновременно на одном и том же `l3extSubnet`.
* Для транзитной маршрутизации между L3Out убедитесь, что настроены соответствующие контракты между External EPG.
* В скрипте отключена проверка TLS-сертификата (`session.verify = False`) для удобства работы с self-signed сертификатами APIC; в production-среде рекомендуется указать путь к корпоративному CA bundle.
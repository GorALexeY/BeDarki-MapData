# BeDarki MapData 0.1.7

Country clipping and reduced render detail by zoom. Installation: INSTALL_0.1.7_RU.md. Prior documentation follows.

# BeDarki MapData 0.1.6

Country clipping and city/street search update. Upload this full source to the existing repository and run the publishing workflow. See INSTALL_0.1.6_RU.md. This archive contains source, not an already published country build.

Previous releases:

# BeDarki MapData 0.1.5

OSM country-wide vector data for BeDarki 0.6.20. Changes: major water areas and named rivers at overview scales; ordinary roads/tracks/paths have their own non-overlapping overview/detail ranges; generic OSM services/shops/amenities retain a clickable label anchor. Raw tags and original geometry are preserved in detail layers and the full source/index. The overview keeps only display/identity/access fields, without duplicating full nested route descriptions; residential/service streets enter at z11, tracks/unclassified roads at z10. A readable map uses scale and collision rules, rather than drawing every point simultaneously.

Upload the entire contents of BeDarki-MapData-0.1.5-Visibility.zip to the root of GorALexeY/BeDarki-MapData, preserving folders. Run Actions -> BeDarki free map data -> main, with publishing enabled. Wait for the full job including publication. Existing data and the last good release remain intact. Install BeDarki 0.6.20 afterwards; update an existing offline package separately from the map download menu.

No IHM/Mapeak data or artwork. Public standard GitHub Actions and Releases only; unchanged source-change check every six hours. No paid runner, owner server, R2 or token setup is introduced by this update.

---

# BeDarki-MapData 0.1.4

Отдельный сборщик картографических данных BeDarki. Android-проект, оформление, ключи приложения, координаты пользователей и токены сюда не входят.

**Статус: проверяемый кандидат инфраструктуры. Действующее приложение 0.6.17 не переключено на этот источник.** Полнота исходного OSM и сохранение тегов не заменяют проверку соответствия всех текущих категорий и оформления на телефоне.

## Что делает

1. Получает полный региональный OSM PBF Israel and Palestine из OSM France, включая Иудею и Самарию. Не скачивает готовые тайлы OSMF.
2. Проверяет контрольную сумму, размер и реальную дату снимка OSM.
3. Сохраняет полный PBF: все исходные географические объекты/теги доступны для дальнейшей переработки. Удалённые OSM France персональные метаданные участников не восстанавливаются.
4. Создаёт SQLite с исходными тегами, узлами дорог, членами отношений/ролями, пространственным индексом и геометрией. Нетегированные узлы хранятся в полном PBF; таблица `objects` содержит тегированные узлы и все дороги/отношения.
5. Присоединяет маркировки и отношения к геометрии исходной дороги до нарезки. Не сопоставляет дороги по приблизительной близости.
6. Создаёт PMTiles со слоями roads, route_overview, barriers, aeroways, peaks, landforms, places, camps, protected, boundaries, waterways, water, buildings, poi, landcover, details, other. Набор фактически присутствующих слоёв записан в манифесте.
7. Проверяет источник, пространственный индекс, тайлы, размеры и контрольные суммы. Публикация возможна только после этих проверок.

`surface`, `tracktype`, ограничения, `colour`, `osmc:symbol`, ref, названия и остальные исходные теги сохраняются. Отсутствующий grade не заменяется догадкой. Grade не выдаётся за разрешение проезда или актуальное состояние дороги.

## Как предотвращаются дубли дорог

У дороги один исходный OSM way, один идентификатор и одна геометрия. Маркировка находится в свойствах того же объекта. Для национальных пеших маршрутов существует обзорное представление тех же линий на малом зуме; его диапазон заканчивается непосредственно перед началом подробного показа этого же участка. Например, track: обзор z5–11, подробный показ с z12; path/footway/steps: обзор z5–12, подробный показ с z13. Разрыва и пересечения диапазонов нет.

**Приложение должно заменить существующие дорожные источники новым источником, а не добавить его сверху.** Простое подключение этого PMTiles поверх текущих слоёв недопустимо. Нужен адаптер новой схемы с сохранением действующего оформления. Он в этот пакет пока не входит.

## Что остаётся отдельно

Небольшие статические границы, маски, справочники, официальные территории, оформление, иконки и шрифты остаются в APK. Высоты/DEM, горизонтали и BRouter не становятся частью OSM PBF: сохраняются нынешние отдельные загрузки и кэш. Погода, радар и фотографии сохраняют свои механизмы получения.

`docs/migration-inventory.json` учитывает все 15 источников и 215 слоёв каждого текущего шаблона. Это учёт источников, **не утверждение о готовом визуальном соответствии**. Участки с неполной/некорректной геометрией отражаются в отчёте; они не дорисовываются придуманными линиями. Полный PBF остаётся доступным для повторной обработки.

## Только бесплатные ресурсы

- Отдельный **публичный** репозиторий `OWNER/BeDarki-MapData`.
- Стандартный GitHub-hosted runner `ubuntu-24.04`. Приватный репозиторий блокируется условием задания.
- Файлы карты публикуются как данные, связанные с выпусками этого программного сборщика, в GitHub Releases.
- Не используются R2, Workers Paid, платные контейнеры, Git LFS, Actions artifacts или Actions cache.
- Предел входного PBF: 256 MiB; одного выходного файла: 1900 MiB; суммарно: 3500 MiB; запас диска: 1 GiB; сборка ограничена по времени. Превышение останавливает сборку. Платный ресурс автоматически не подключается.
- При неизменных исходных данных **и коде сборщика** тяжёлая обработка пропускается. Сбой не заменяет последнюю опубликованную версию.
- Сначала загружается черновик выпуска, затем проверяются все его файлы и только после этого выпуск становится публичным.
- Бесплатность относится к выбранным текущим условиям платформы, а не к бессрочной гарантии её политики или доступности. Лимиты репозитория и допустимое использование нужно соблюдать; GitHub не обещает картографический SLA.

## Первый запуск в GitHub

1. Создать публичный `BeDarki-MapData` в нужном аккаунте GitHub.
2. Поместить содержимое этого пакета в корень репозитория, включая `.github/workflows/mapdata.yml`. Не загружать туда папку Android-проекта.
3. Открыть Actions → BeDarki free map data → Run workflow. Первый запуск без `publish` проверит сборку; отдельный запуск с `publish` опубликует кандидата. После включения workflow расписание каждые 6 часов также публикует проверенные новые снимки.
4. Для сборки по расписанию используется встроенный `GITHUB_TOKEN`; отдельные Cloudflare-токены не требуются. Секреты в исходники не добавляются.
5. Загружать комплект данных вручную в приложение сейчас не нужно. Приложение не меняется, пока не готов и не проверен адаптер.

Расписание проверки источника: каждые 6 часов, в 00:17, 06:17, 12:17 и 18:17 UTC. Тяжёлая сборка выполняется только при изменении снимка или сборщика. Проверки не ускоряют обновление исходного PBF у OSM France. Планировщик GitHub может задержать запуск; расписание не является гарантией точного времени. В неактивных публичных репозиториях GitHub может отключать расписание.

## Локальная проверка разработчика

Нужны Linux, Python 3.12, компилятор C++, sqlite3/zlib headers и git. У пользователя телефона эта обработка не выполняется.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
# Tippecanoe: собрать commit из toolchain.json, как в workflow.
.venv/bin/python scripts/build.py --tippecanoe /path/to/tippecanoe
.venv/bin/python scripts/verify.py --directory dist --database build/collection/objects.sqlite
# Только проверка возможности публикации, без записи:
.venv/bin/python scripts/publish.py --repository OWNER/BeDarki-MapData
# Явная публикация:
.venv/bin/python scripts/publish.py --repository OWNER/BeDarki-MapData --publish
```

Результаты: `israel.pmtiles`, `objects.sqlite.gz`, полный `israel.osm.pbf`, отчёт, манифест SHA-256. Полный SQLite является техническим индексом сборщика, а PBF сохраняется для исходных данных/ODbL. Их загрузка на телефон не является условием отображения онлайн-карты; компактный мобильный поиск и выбор офлайн-компонентов относятся к следующему этапу адаптера. Это файлы облачной публикации, а не обязательный GeoData-архив для ручной подготовки пользователем.

## Следующие обязательные проверки перед подключением приложения

- Адаптировать новые исходные поля к текущим стилям/классификаторам без изменения дизайна.
- Сверить все текущие категории POI, полигоны/подписи, условия доступа, национальные маршруты и служебные источники.
- На телефоне проверить чистую установку, движение карты, офлайн и отсутствие второй линии дороги.
- Проверить HTTP Range уже на **нашем опубликованном** файле, задержки и кэш.
- Для браузера нужен CORS на источнике или отдельный проверенный бесплатный прокси. GitHub Releases в проведённой пробе Range возвращает, но CORS не разрешает. Поэтому готовность веб-доставки не заявляется.

## Источники и условия

- OSM: https://www.openstreetmap.org/copyright
- OSM France: https://download.openstreetmap.fr/extracts/asia/
- GitHub Actions: https://docs.github.com/en/billing/concepts/product-billing/github-actions
- GitHub Releases: https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases
- Tippecanoe: https://github.com/felt/tippecanoe (BSD-2-Clause, закреплённый commit).
- PyOsmium: https://osmcode.org/pyosmium/ (BSD-2-Clause).

Данные OSM и производная база распространяются с атрибуцией OpenStreetMap contributors и условиями ODbL 1.0; полный региональный исходник входит в выпуск. Лицензии зависимостей сохраняются. Сторонние официальные границы, DEM и фотографии не копируются в этот публичный репозиторий.

## Изменение источника в 0.1.1

Полный региональный PBF берётся у OpenStreetMap France: `israel_and_palestine.osm.pbf`. Доступ к этому PBF и его MD5 проверен из GitHub Actions. Состав и геометрия отдельных объектов могут отличаться от снимка Geofabrik из-за даты обновления и границы извлечения. Исторические отчёты 0.1.0 относятся к прежнему источнику. Новая полная сборка и проверка тайлов выполняются заново перед публикацией. Оформление и Android-приложение на новый источник пока не переключены.

## Адаптер представления 0.1.3

Резервированные поля bd_* описывают оформление; они не меняют исходные OSM-теги и не являются разрешением проезда. Слой map_labels содержит один подготовленный до нарезки якорь на исходный объект. Полный PBF и исходные теги остаются в техническом индексе.

Мобильные компоненты: search.sqlite.gz (индекс имён), trails.json (проверенные идентичности), trail-ID.json.gz (полная геометрия и ID узлов). Фрагменты MVT не склеиваются в полные маршруты. Недостающие координаты разделяют непрерывные части. Конфигурация символов включена в fingerprint. PNG/SVG остаются в приложении.

## Исправление 0.1.4

Единичные точки утверждённых POI вычисляются по полной геометрии также для зданий и других площадных классов. Храм, музей или памятник, заданный полигоном здания, получает значок без дублирования на фрагментах тайлов. Добавлена проверка реального полигонального building=church + amenity=place_of_worship. APK требует 0.1.4 или новее. Основной набор дорог, оригинальные теги, поиск и топология троп не подменяются.

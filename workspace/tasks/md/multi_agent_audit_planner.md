# Как работает Multi-Agent Audit Router (LangGraph) — шпаргалка

Коротко: это **3 изолированных графа** (`forensic`, `fx`, `group`) с одинаковой схемой (`classifier` → `agent` ↔ `tools`), которые делят **один `MemorySaver`**, но хранят историю отдельно по `thread_id`. Сначала запускается батч из 3 поездок через `asyncio.gather`, а потом открывается интерактивный CLI с переключением агента и треда.

---

## 1. Главные понятия (простыми словами)

- **`ModelState`** — общее состояние внутри одного графа:
  - `messages`: история переписки (`add_messages` **дописывает** новые сообщения в конец).
  - `tasks`: список категорий расчётов (`stay_cost`, `daily_food_cost`, `transport_cost`) для текущего хода. Без reducer'а → **перезаписывается** на каждом проходе классификатора.
  - `trip_id`: строковый ID поездки (в текущем коде объявлен в state, но отдельно в узлах не обновляется).
  - `audit_status`: список статусов (`ok` / `quarantine`) — заготовка под аудит, в текущем коде не заполняется.
- **`tasks`** — это **подсказка о том, какие статьи расходов затронуты в последнем сообщении**. В этом скрипте `tasks` **не** режет список тулов (модель всё равно получает `ALL_TOOLS` через `bind_tools`), а только попадает в текст `tasks_hint`.
- **`shared_memory = MemorySaver()`** — общий чекпоинтер в ОЗУ. Разделение идёт не по графу, а по ключу `config["configurable"]["thread_id"]` (`forensic:TRIP-0026`, `fx:TRIP-0003`, `group:TRIP-0002`).
- **`ALL_GRAPHS` и `DEFAULT_THREADS`** — два словаря для CLI: первый хранит скомпилированные графы, второй — дефолтный `thread_id` для каждой роли.

---

## 2. Как работают ключевые методы (детально, шаг за шагом)

### 1. `classify_msg(state, llm)` — классификация намерений текущего хода
1. **Берёт входной текст:** достаёт `last_msg = state["messages"][-1].content` — анализирует только последнее сообщение (пришедшее в этом ходу `HumanMessage`), без подмешивания прошлых реплик из `state["messages"]`.
2. **Готовит structured-выход:** вызывает `llm.with_structured_output(MessageClassifier)`, чтобы привязать схему Pydantic (`tasks: list[CostTasks]`, `reason: str`).
3. **Отправляет запрос:** передаёт `system`-инструкцию (какие слова относятся к `stay_cost`, `daily_food_cost`, `transport_cost` и как трактовать правки вроде `now 3 people`) и `user`-сообщение `last_msg`.
4. **Нормализует результат:** дедуплицирует `result.tasks` через `list(dict.fromkeys(result.tasks))`, сохраняя порядок.
5. **Обновляет state:** возвращает `{"tasks": tasks}`. Поскольку у `tasks` в `ModelState` нет reducer'а, это значение **перезаписывает** прошлый список `tasks`.
   - *(В коде есть опечатка в описании поля: `Useа empty list`.)*

---

### 2. `run_thread(graph, thread_id, request_prompt)` — запуск одного хода в изолированном треде
1. **Собирает конфиг:** формирует `config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 20}`:
   - `thread_id` определяет, какой именно поток истории достать и обновить в `shared_memory`;
   - `recursion_limit` ограничивает число переходов по графу (защита от бесконечного цикла `agent ↔ tools`).
2. **Запускает граф:** вызывает `await graph.ainvoke({"messages": [HumanMessage(content=request_prompt)]}, config=config)`.
3. **Подтягивает и мержит историю:** LangGraph загружает последний чекпоинт для `thread_id` (или стартует с пустого `ModelState`), прогоняет редьюсер `add_messages` (дописывая новое `HumanMessage` в конец `messages`), исполняет узлы `classifier` → `agent` ↔ `tools` → `END` и на каждом шаге сохраняет снапшоты в `MemorySaver`.
4. **Извлекает ответ:** берёт финальное сообщение `result["messages"][-1].content`, прогоняет через `extract_text(...)` (чтобы корректно достать текст при многочастном контенте) и возвращает кортеж `(thread_id, text)`.

---

### 3. `build_agent(state)` — сборка промпта и вызов LLM с инструментами
1. **Читает задачи хода:** берёт `tasks = state.get("tasks") or []` и формирует `tasks_hint` (либо список распознанных категорий, либо подсказку посмотреть историю / ответить напрямую).
2. **Склеивает системный промпт в три слоя:**
   - **Базовый промпт** (*«You are a pragmatic trip budget planner...»*) — сквозной контракт: не считать в уме, всегда звать `calc_*`, переиспользовать неизменённые параметры из истории, объяснять ошибки тулов, давать итог.
   - **`tasks_hint`** — подсказка от `classify_msg` по текущему ходу.
   - **`agent_prompt`** — специализация графа:
     - `forensic` — аномалии, нули/отрицательные значения, расхождения;
     - `fx` — сравнение EUR/USD, сдвиг курса `+10%`, инфляция еды;
     - `group` — стоимость на человека и чувствительность к `+1` участнику / `+1` ночи.
3. **Формирует контекст для модели:** собирает плоский список `[system, *state["messages"]]` (системная инструкция + вся история текущего `thread_id` с учётом `ToolMessage`).
4. **Вызывает LLM:** запускает `llm_with_tools.ainvoke(...)` (где `ALL_TOOLS` уже привязаны через `bind_tools`).
   - Если нужны расчёты — возвращает `AIMessage` с `tool_calls`, затем `tools_condition` ведёт в `ToolNode(ALL_TOOLS, handle_tool_errors=True)`, а после `ToolMessage` поток возвращается в `agent` для финального ответа.
   - Если тулы не нужны — сразу уходит в `END`.
5. **Возвращает обновление:** отдаёт `{"messages": [response_from_ai]}`, который `add_messages` дописывает в историю треда.
   - *(Нюанс: фраза «inspect history or answer directly» при пустом `tasks_hint` иногда конфликтует с жёстким «Always call tools» из `agent_prompt`.)*
   
---

## 3. В какой последовательности идёт выполнение в коде

### Этап 1. Импорт и подготовка данных (до `main()`)
1. Читает `CSV_DIR / "trips_250.csv"`, убирает дубликаты по `trip_id`, фильтрует пропуски и некорректные `nights`, `people`, цены.
2. Считает `validated_trips` и `grouped_data` по городам.
   - *Баги в текущем скрипте:* `replace({"USD": "EUR", "N/A": None})` ломает валюты, `stay_cost_usd` и `transport_cost_usd` умножаются на `rate` дважды, а в `food_cost_usd` стоят минусы (`-`) вместо умножения (`*`).

### Этап 2. Инициализация и сборка графов (`main()`)
1. `key_validator.check_key()` → `init_chat_model(MODEL, ...)` → создаётся `shared_memory = MemorySaver()`.
2. Трижды вызывается `build_graph(...)` с разными `agent_prompt` и одним `shared_memory`:
   - `forensic_auditor_graph`
   - `fx_hedge_graph`
   - `group_optimizer_graph`
3. Собираются `ALL_GRAPHS`, `DEFAULT_THREADS` и стартовые `active_agent = "group"`, `active_thread_id = "group:TRIP-0002"`.

### Этап 3. Параллельный батч-аудит (`asyncio.gather`)
1. Запускаются 3 корутины `run_thread(...)` одновременно:
   - `forensic:TRIP-0026` (намеренно `0.0` ночей → проверка обработки ошибок тулов);
   - `fx:TRIP-0003` (`EUR`, курс `1.1`);
   - `group:TRIP-0002` (`USD`, 4 человека, 5 ночей).
2. Печатаются блоки `=== <thread_id> ===`.

### Этап 4. Внутри каждого `ainvoke` (один ход)
1. **Загрузка состояния** по `thread_id` из `shared_memory` + добавление нового `HumanMessage`.
2. **`classifier` (`partial(classify_msg, llm=llm)`)** → записывает `tasks` в `ModelState`.
3. **`agent` (`build_agent`)** → собирает `system` (`базовый + tasks_hint + agent_prompt`), вызывает `llm_with_tools.ainvoke([system, *state["messages"]])`, дописывает `AIMessage`.
4. **`tools_condition`**:
   - есть `tool_calls` → **`tools` (`ToolNode(..., handle_tool_errors=True)`)** → `ToolMessage` (или текст ошибки при `ValueError`) → **обратно в `agent`**;
   - нет `tool_calls` → **`END`**.
5. После финального `AIMessage` чекпоинтер сохраняет новый снапшот под `(thread_id, checkpoint_id)`.

### Этап 5. Интерактивный CLI-цикл (`while True`)
1. Читает ввод через `asyncio.to_thread(input, ...)`.
2. `exit` → выход из цикла.
3. `agent <name>` → меняет `active_agent` и подставляет `DEFAULT_THREADS[name]`.
4. `thread <id>` → меняет только `active_thread_id` (для ручной проверки изоляции или возврата к старому треду).
5. Обычный текст → вызывает `run_thread(ALL_GRAPHS[active_agent], active_thread_id, user_input)` и печатает ответ.
# LangGraph Multi-Agent & ReAct Sandbox

Модульный граф на LangGraph с маршрутизацией запросов (`classifier` → `router` → `therapist` / `logical` / `business`), структурированным выводом на Pydantic v2, персистентностью через checkpointer и ReAct-циклом с инструментами.

## 1. Память и чекпоинты (Persistence & Threads)

**Что это:** Checkpointer — это слой сохранения снимков `AgentState` после каждого шага графа. Ключ изоляции диалога — `thread_id` в `config={"configurable": {"thread_id": ...}}`. Без чекпоинтера граф «забывает» всё после `ainvoke`.

**Бэкенды:**
- `MemorySaver` / `InMemorySaver` — в оперативке, для тестов и локальных экспериментов (упадёт при перезапуске процесса).
- `SqliteSaver` — в файл `.db`, удобно для локального CLI/скриптов с сохранением между запусками.
- `PostgresSaver` — для продакшена и нескольких инстансов сервиса.

**Операции над состоянием:**
- `aget_state(config)` / `get_state(config)` — прочитать текущий снимок состояния и `next` (какой узел следующий).
- `aget_state_history(config)` / `get_state_history(config)` — история чекпоинтов (нужен `checkpoint_id` для «отката» / time-travel).
- `aupdate_state(config, values, as_node=...)` — вручную дописать/подменить ключи в state (например, подложить контекст или ветвиться от старого `checkpoint_id`).

## 2. Инструменты и циклы (Tools, ToolNode, ReAct)

**Что это:** паттерн ReAct (Reason + Act) — цикл `agent -> tools -> agent`:
1. Модель с привязанными инструментами (`llm.bind_tools(tools)`) решает: ответить текстом или вернуть `AIMessage.tool_calls`.
2. `tools_condition` смотрит на последнее сообщение: если есть `tool_calls` — ведёт в узел `"tools"`, иначе в `END`.
3. `ToolNode(tools)` исполняет функции (в т.ч. параллельно и с перехватом ошибок при `handle_tool_errors=True`) и кладёт `ToolMessage` в `messages` через `add_messages`.
4. Ребро `tools -> agent` возвращает управление модели уже с результатом инструмента.

## Замечания по интеграции в текущий проект
- Не смешивайте `bind_tools` и `with_structured_output` в одном вызове без необходимости: классификатор и `BusinessAdvice` лучше держать на структурированном выходе, а инструменты подключать в отдельном ReAct-подграфе или узле.
- Для async-сервисов с `SqliteSaver` / `PostgresSaver` используйте асинхронные реализации из `langgraph-checkpoint-sqlite` / `langgraph-checkpoint-postgres` и управляйте жизненным циклом соединения/пула.
- Задавайте `recursion_limit` в `config`, чтобы ограничить глубину циклов `agent -> tools -> agent`.
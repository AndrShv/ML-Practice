# Как работает Trip Budget Planner (LangGraph) — шпаргалка

Коротко: это **граф из 3 узлов** (`classifier` → `agent` ↔ `tools`), у которого есть **общая память (`ModelState`)** и **сохранялка истории (`checkpointer`)**.

---

## 1. Главные понятия (простыми словами)

- **`ModelState`** — общее состояние, которое ездит между всеми узлами графа:
  - `messages`: история чата. Из-за `add_messages` новые сообщения **дописываются** к старым.
  - `tasks`: список категорий (`stay_cost`, `daily_food_cost`, `transport_cost`), который придумали мы сами. Reducer'а нет → на каждом ходе **перезаписывается**.
- **`config` (с `thread_id`)** — «ключ» / ID конкретной переписки. По нему граф понимает, чью историю доставать.
- **`checkpointer`** — движок хранения истории (у нас `MemorySaver()` — хранит всё **в ОЗУ**; после остановки скрипта всё пропадёт).
- **`snapshot` (`StateSnapshot`)** — «фотография» состояния в конкретной точке выполнения:
  - `snapshot.values` → весь `ModelState` (`messages`, `tasks`).
  - `snapshot.next` → какой узел должен сработать следующим (`()` = всё готово, граф ждёт новое сообщение).
  - `snapshot.config` → конфиг этого конкретного шага (там лежит `checkpoint_id`, от него можно сделать ветку).

---

## 2. Порядок запуска: кто кого вызывает

### Шаг А. Старт в `main()`
1. `key_validator.check_key()` → достаём API-ключ.
2. `init_chat_model(MODEL, ...)` → создаём объект LLM (`gemini-3.5-flash-lite`).
3. `build_graph(llm, checkpointer=MemorySaver())`:
   - прикрепляет к LLM схемы 3 тулов через `llm.bind_tools(TOOLS)` → получаем `llm_with_tools`;
   - регистрирует 3 узла: `classifier`, `agent`, `tools`;
   - соединяет их рёбрами:
     - `START` → `classifier`
     - `classifier` → `agent`
     - `agent` → (условие `tools_condition`) → либо `tools`, либо `END`
     - `tools` → `agent`
   - компилирует граф с `checkpointer` (если не передали — ставится `MemorySaver()`).
4. Создаётся `config = {"configurable": {"thread_id": "trip-thread-1"}, "recursion_limit": 25}`.

### Шаг Б. Один ход пользователя (`await graph.ainvoke(..., config=config)`)
1. Граф берёт `thread_id` из `config` и просит `checkpointer` достать последний `snapshot`:
   - если `snapshot` пустой → создаёт новый `ModelState`;
   - если есть → подтягивает старые `messages` и дописывает новое `HumanMessage`.
2. **Узел `classifier` (`classify_msg`)**:
   - берётся через `partial(classify_msg, llm=llm)`, потому что сам граф передаёт в узел только `state`;
   - читает последние 3 сообщения (чтобы follow-up вроде «а если нас трое?» не терял контекст);
   - через `with_structured_output(MessageClassifier)` возвращает `{"tasks": [...]}` — обновляет `state["tasks"]`.
3. **Узел `agent` (`agent_node`)**:
   - достаёт `tasks` из `state` и собирает подсказку `tasks_hint`;
   - склеивает `system`-промпт + `tasks_hint`;
   - вызывает `llm_with_tools.ainvoke([system, *state["messages"]])` (`*` распаковывает список сообщений в один плоский список);
   - модель сама решает: вернуть `AIMessage` с `tool_calls` (если надо посчитать) или сразу текстовый ответ;
   - возвращает `{"messages": [response_from_ai]}` → `add_messages` дописывает его в историю.
4. **Развилка `tools_condition`**:
   - если в последнем `AIMessage` есть `tool_calls` → идём в узел **`tools`** (`ToolNode`);
   - если нет → идём в **`END`** (ход завершён).
5. **Узел `tools` (`ToolNode(TOOLS, handle_tool_errors=True)`)**:
   - вызывает нужную функцию: `calc_stay_cost`, `calc_transport_cost` или `calc_daily_food`;
   - если тул упал с `ValueError` → `handle_tool_errors=True` превращает ошибку в `ToolMessage`, чтобы модель не уронила скрипт, а объяснила проблему;
   - возвращает `ToolMessage` в `state["messages"]` и отправляет поток **обратно в `agent`**.
6. **`agent` (повторный заход после тулов)**:
   - теперь в `state["messages"]` уже есть результаты от тулов (`ToolMessage`);
   - модель собирает финальный понятный ответ и больше не вызывает тулы → `tools_condition` отправляет в `END`.
7. После каждого шага `checkpointer` сохраняет новый `snapshot` под `(thread_id, checkpoint_id)`.

---

## 3. Почему нельзя `asyncio.gather` на одном `thread_id`
- Оба `ainvoke` одновременно лезут в одну и ту же историю в `checkpointer`.
- Возникает гонка (race condition): второй ход может стартовать до ответа первого, потерять контекст или перезаписать чекпоинт.
- **Как правильно:**
  - один диалог (`thread_id` общий) → **строго по очереди** (`await out1`, потом `await out2`);
  - разные диалоги (`trip-A`, `trip-B`) → можно через `asyncio.gather`.

---

## 4. Аудит и Time-Travel (ветвление)

```python
snapshot = await graph.aget_state(config)
print("Сообщений в треде:", len(snapshot.values.get("messages", [])))
print("Следующий узел:", snapshot.next)

# Достаём всю историю шагов (от нового к старому)
history = []
async for s in graph.aget_state_history(config):
    history.append(s)

# Берём нужный старый завершённый снапшот
older = history[2]
for s in history:
    if not s.next:
        older = s
        break

# Создаём НОВУЮ ветку от older (старая история не затирается)
fork_config = await graph.aupdate_state(
    older.config,
    {"messages": [HumanMessage(content="Пересчитай только еду на 5 дней для 2 человек по $40/день")]},
)

# Продолжаем выполнение с нового состояния (None = новых данных сверху не добавлять)
branched = await graph.ainvoke(None, config=fork_config)
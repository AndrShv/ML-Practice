# Шпаргалка по методам LangGraph и ограничениям Pydantic `Field`

Документ оформлен в виде справочника по самым востребованным методам, функциям и константам `langgraph` (включая базовые связки с `langchain`), а также по основным ограничениям и параметрам `Field` в `pydantic` v2.

---

## 1. LangGraph (`langgraph`)

### 1.1. Построение и компиляция графа (`StateGraph`, `CompiledStateGraph`)

| Метод / константа / функция | Что делает и для чего нужен | Возвращаемый тип |
|---|---|---|
| `StateGraph(State)` | Создаёт конструктор графа, привязанный к схеме состояния (`TypedDict` или Pydantic `BaseModel`). | `StateGraph` |
| `START` / `END` | Специальные виртуальные узлы входа и выхода графа (`from langgraph.constants import START, END` или `langgraph.graph`). | `str` / служебная константа |
| `StateGraph.add_node(name, action)` | Регистрирует узел графа с именем `name` и привязывает к нему функцию (обычную или `async`) либо `Runnable`. | `StateGraph` (в новых версиях — `Self`) |
| `StateGraph.add_edge(start_key, end_key)` | Добавляет безусловный (прямой) переход от одного узла к другому. | `StateGraph` |
| `StateGraph.add_conditional_edges(source, path, path_map)` | Добавляет ветвление: функция `path(state)` возвращает ключ, по которому словарь `path_map` выбирает следующий узел. | `StateGraph` |
| `StateGraph.compile(checkpointer=..., interrupt_before=...)` | Проверяет связи графа и собирает его в исполняемый объект; позволяет подключить память (`checkpointer`) и точки остановки. | `CompiledStateGraph` |
| `add_messages` | Функция-редьюсер для `Annotated[list, add_messages]`: дописывает новые сообщения в список и обновляет существующие по `id`, а не перезаписывает всё поле. | `list[BaseMessage]` (функция-редьюсер) |
| `operator.add` | Встроенный редьюсер из модуля `operator` для `Annotated[list, operator.add]`: объединяет списки (или складывает числа) при возврате из узлов. | `list` / `int` / `float` |

### 1.2. Запуск, стриминг и управление выполнением (`CompiledStateGraph`)

| Метод | Что делает и для чего нужен | Возвращаемый тип |
|---|---|---|
| `graph.invoke(input, config=...)` | Синхронно запускает граф до конца (`END` или точки прерывания) и возвращает финальное состояние. | `dict[str, Any]` |
| `await graph.ainvoke(input, config=...)` | Асинхронно запускает граф до конца и возвращает финальное состояние. | `dict[str, Any]` |
| `graph.stream(input, config=..., stream_mode=...)` | Синхронно отдаёт промежуточные результаты по шагам (`"updates"`, `"values"`, `"messages"`). | `Iterator[dict[str, Any] \| Any]` |
| `async for chunk in graph.astream(...)` | Асинхронно стримит шаги выполнения или токены ответа модели по мере работы графа. | `AsyncIterator[dict[str, Any] \| Any]` |
| `graph.get_state(config)` | Возвращает снимок текущего состояния графа для конкретного `thread_id` (работает при подключённом `checkpointer`). | `StateSnapshot` |
| `graph.update_state(config, values, as_node=...)` | Вручную изменяет состояние графа в указанном потоке (`thread_id`) — удобно для сценариев *human-in-the-loop*. | `RunnableConfig` |
| `graph.get_state_history(config)` | Возвращает историю всех сохранённых состояний (чекпоинтов) диалога в обратном хронологическом порядке. | `Iterator[StateSnapshot]` |

### 1.3. Готовые узлы, инструменты, память и визуализация

| Метод / класс / функция | Что делает и для чего нужен | Возвращаемый тип |
|---|---|---|
| `ToolNode(tools)` | Готовый узел из `langgraph.prebuilt`, который автоматически выполняет вызовы инструментов (`tool_calls`), запрошенные моделью. | `ToolNode` (`Runnable`) |
| `tools_condition(state)` | Готовая функция-маршрутизатор из `langgraph.prebuilt` для `add_conditional_edges`: направляет в `"tools"`, если есть `tool_calls`, иначе в `END`. | `Literal["tools", "__end__"]` |
| `MemorySaver()` / `InMemorySaver()` | Чекпоинтер для хранения истории состояний в оперативной памяти (разделение сессий через `{"configurable": {"thread_id": "..."}}`). | `InMemorySaver` |
| `Command(update=..., goto=...)` | Специальный возвращаемый объект из узла: позволяет одновременно обновить `State` и явно указать следующий узел без отдельного роутера. | `Command` |
| `interrupt(value)` | Приостанавливает выполнение графа внутри узла и запрашивает ввод/подтверждение от человека (возобновляется через `Command(resume=...)`). | `Any` (значение, переданное при `resume`) |
| `llm.with_structured_output(Schema)` | Оборачивает модель LangChain так, чтобы она возвращала строго валидированный объект Pydantic вместо сырого текста. | `Runnable` → экземпляр `Schema` |
| `llm.bind_tools(tools)` | Привязывает список функций/инструментов (`@tool`) к модели, чтобы она могла формировать `tool_calls`. | `Runnable` |
| `graph.get_graph()` | Возвращает внутреннее графовое представление скомпилированного графа для инспекции или отрисовки. | `Graph` |
| `Graph.draw_mermaid()` | Генерирует текстовое описание графа в синтаксисе Mermaid. | `str` |
| `Graph.draw_mermaid_png()` | Рендерит схему графа в PNG-картинку в виде байтов (через API `mermaid.ink` или локальный рендерер). | `bytes` |
| `Graph.draw_ascii()` | Строит текстовую ASCII-схему графа прямо для вывода в консоль. | `str` |

---

## 2. Pydantic (`pydantic.Field` и ограничения типов)

В `pydantic` v2 ограничения задаются внутри `Field(...)` или через `typing.Annotated`. При нарушении правил при создании модели или парсинге ответа LLM выбрасывается `ValidationError`.

### 2.1. Базовые параметры `Field(...)`

| Параметр / синтаксис | Что делает и для чего нужен | Пример использования |
|---|---|---|
| `default` / первый аргумент | Задаёт значение по умолчанию, если поле не передано. | `role: str = Field("user")` |
| `...` (Ellipsis) | Явно помечает поле как **обязательное** (без значения по умолчанию). | `query: str = Field(...)` |
| `default_factory` | Вызывает функцию для создания нового изменяемого объекта по умолчанию (для `list`, `dict`, `datetime.now`). | `tags: list[str] = Field(default_factory=list)` |
| `description` | Текстовое описание поля; **критически важно для LLM** при `with_structured_output()`, так как попадает в JSON Schema. | `intent: str = Field(..., description="Категория запроса")` |
| `title` | Человекочитаемый заголовок поля в генерируемой JSON Schema. | `age: int = Field(..., title="Возраст клиента")` |
| `examples` | Список примеров допустимых значений для схемы и документации (помогает LLM точнее заполнять поле). | `city: str = Field(..., examples=["Kyiv", "Odesa"])` |
| `alias` / `validation_alias` / `serialization_alias` | Позволяет принимать или сериализовать поле под другим именем (например, `camelCase` из JSON в `snake_case` Python). | `user_id: int = Field(..., alias="userId")` |
| `exclude` | Исключает поле при вызове `model.model_dump()` и `model.model_dump_json()`. | `secret_token: str = Field(..., exclude=True)` |
| `frozen` | Делает конкретное поле неизменяемым после создания объекта. | `id: int = Field(..., frozen=True)` |
| `repr` | Управляет тем, будет ли поле отображаться при выводе объекта через `print()` / `repr()`. | `raw_html: str = Field(..., repr=False)` |

### 2.2. Числовые ограничения (`int`, `float`, `Decimal`)

| Ограничение | Что проверяет | Пример использования |
|---|---|---|
| `gt` | Строго больше (`>`): *greater than*. | `price: float = Field(..., gt=0)` |
| `ge` | Больше или равно (`>=`): *greater than or equal*. | `age: int = Field(..., ge=18)` |
| `lt` | Строго меньше (`<`): *less than*. | `discount: float = Field(..., lt=1.0)` |
| `le` | Меньше или равно (`<=`): *less than or equal*. | `score: int = Field(..., ge=1, le=10)` |
| `multiple_of` | Значение должно быть кратно указанному числу. | `step: int = Field(..., multiple_of=5)` |
| `allow_inf_nan` | Разрешает или запрещает `inf`, `-inf` и `NaN` для `float` (по умолчанию `True`). | `metric: float = Field(..., allow_inf_nan=False)` |

### 2.3. Ограничения для строк (`str`)

| Ограничение | Что проверяет | Пример использования |
|---|---|---|
| `min_length` | Минимальная длина строки (в символах). | `username: str = Field(..., min_length=3)` |
| `max_length` | Максимальная длина строки (в символах). | `summary: str = Field(..., max_length=200)` |
| `pattern` | Проверка строки по регулярному выражению (*regex*). | `code: str = Field(..., pattern=r"^[A-Z]{3}-\d{3}$")` |
| `strict` | Запрещает автоматическое приведение типов (например, числа `123` в строку `"123"`). | `name: str = Field(..., strict=True)` |

### 2.4. Ограничения для коллекций (`list`, `set`, `tuple`, `dict`)

| Ограничение | Что проверяет | Пример использования |
|---|---|---|
| `min_length` | Минимальное количество элементов в списке, множестве или словаре. | `items: list[str] = Field(..., min_length=1)` |
| `max_length` | Максимальное количество элементов в коллекции. | `top_k: list[str] = Field(..., max_length=5)` |

### 2.5. Популярные встроенные типы-ограничители (дополнение к `Field`)

| Конструкция / тип | Что делает и для чего нужен | Пример использования |
|---|---|---|
| `Literal[...]` | Ограничивает значение строгим набором констант (основной способ для классификаторов в LLM). | `route: Literal["logical", "emotional", "business"]` |
| `Annotated[T, Field(...)]` | Позволяет прикрепить ограничения `Field` напрямую к типу и переиспользовать его в разных моделях. | `PositiveInt = Annotated[int, Field(gt=0)]` |
| `EmailStr` / `HttpUrl` | Встроенные типы Pydantic для валидации email-адресов и URL (для `EmailStr` нужен пакет `email-validator`). | `website: HttpUrl` |
| `model.model_dump()` | Преобразует экземпляр Pydantic-модели в обычный словарь Python. | `data = result.model_dump()` |
| `model.model_dump_json()` | Сериализует экземпляр Pydantic-модели в JSON-строку. | `json_str = result.model_dump_json(indent=2)` |
| `Model.model_validate(obj)` | Создаёт и валидирует экземпляр модели из словаря или другого объекта. | `user = User.model_validate(raw_dict)` |
# Как работает RAG: чанкинг, эмбеддинги, поиск и генерация

Конспект с диаграммами по этапам Retrieval-Augmented Generation (на примере `handbook.md`, `nomic-embed-text` и `qwen3:4b-instruct`).

---

## 1. Зачем вообще нужен RAG

Без RAG модель опирается только на веса после обучения — поэтому на внутренние факты (например, код сигнализации Byte Bistro) она либо отвечает, что данных нет, либо выдумывает. С RAG модель не дообучается: ей просто подкладывают нужный кусок документа прямо перед генерацией.

```mermaid
%%{init: {'themeVariables': {'primaryTextColor': '#000000', 'textColor': '#000000'}, 'themeCSS': '.nodeLabel, .cluster-label, .nodeLabel p, .cluster-label p { font-weight: 700 !important; }'}}%%
flowchart LR
    Q["Question: What's the alarm code at Byte Bistro?"]
    Q --> NO["Без RAG: LLM<br/>'I don't know / no record'"]
    Q --> YES["С RAG: handbook.md<br/>(нужный чанк) + LLM"]
    YES --> ANS["'The alarm code is 4417.'"]

    classDef question fill:#dbeafe,stroke:#2563eb,color:#000000,font-weight:bold
    classDef bad fill:#fee2e2,stroke:#dc2626,color:#000000,font-weight:bold
    classDef process fill:#ede9fe,stroke:#7c3aed,color:#000000,font-weight:bold
    classDef good fill:#dcfce7,stroke:#16a34a,color:#000000,font-weight:bold
    class Q question
    class NO bad
    class YES process
    class ANS good
```

---

## 2. Три буквы RAG: R — A — G

* **Retrieval** — находим фрагменты документов, релевантные вопросу.
* **Augmented** — добавляем найденные фрагменты в промпт.
* **Generation** — LLM формирует ответ, опираясь на этот контекст.

```mermaid
%%{init: {'themeVariables': {'primaryTextColor': '#000000', 'textColor': '#000000'}, 'themeCSS': '.nodeLabel, .cluster-label, .nodeLabel p, .cluster-label p { font-weight: 700 !important; }'}}%%
flowchart TD
    R["R — Retrieval<br/>Найти релевантные чанки"] --> A["A — Augmented<br/>Собрать промпт: инструкция + чанки + вопрос"]
    A --> G["G — Generation<br/>Сгенерировать ответ на основе контекста"]

    classDef r fill:#dbeafe,stroke:#2563eb,color:#000000,font-weight:bold
    classDef a fill:#fef3c7,stroke:#d97706,color:#000000,font-weight:bold
    classDef g fill:#dcfce7,stroke:#16a34a,color:#000000,font-weight:bold
    class R r
    class A a
    class G g
```

---

## 3. Этап подготовки (офлайн / индексация: шаги 0 → 1 → 2)

Документы режутся на чанки (например, по `\n\n`), каждый чанк превращается в вектор через `nomic-embed-text` (для `handbook.md` получается матрица `(8, 768)`), и эти векторы сохраняются в памяти или кэше.

```mermaid
%%{init: {'themeVariables': {'primaryTextColor': '#000000', 'textColor': '#000000'}, 'themeCSS': '.nodeLabel, .cluster-label, .nodeLabel p, .cluster-label p { font-weight: 700 !important; }'}}%%
flowchart LR
    M["0. Models<br/>nomic-embed-text + qwen3:4b-instruct"]
    DOC["handbook.md"] --> C["1. Chunk<br/>Режем текст на куски<br/>(например, по \\n\\n)"]
    C --> E["2. Embed<br/>Каждый чанк -> вектор<br/>(shape: 8 x 768)"]
    M -.-> E
    E --> IDX["Индекс в памяти / кэше<br/>(матрица векторов + тексты)"]

    classDef model fill:#ede9fe,stroke:#7c3aed,color:#000000,font-weight:bold
    classDef data fill:#dbeafe,stroke:#2563eb,color:#000000,font-weight:bold
    classDef step fill:#fef3c7,stroke:#d97706,color:#000000,font-weight:bold
    classDef store fill:#dcfce7,stroke:#16a34a,color:#000000,font-weight:bold
    class M model
    class DOC data
    class C,E step
    class IDX store
```

**Как работает chunking:**
* Если передать файл целиком, он может не влезть в контекст или размыть внимание модели.
* Слишком мелкие куски теряют смысл (например, заголовок отдельно от правила).
* На практике полезно добавлять `overlap` (перекрытие между чанками) и кэшировать векторы по хэшу файла, чтобы не гонять эмбеддинги повторно.

---

## 4. Этап запроса (онлайн / retrieval + генерация: шаги 3 → 4)

Вопрос переводится в вектор той же моделью, сравнивается со всеми чанками, и `top-k` фрагментов уходят в промпт к `qwen3:4b-instruct`.

```mermaid
%%{init: {'themeVariables': {'primaryTextColor': '#000000', 'textColor': '#000000'}, 'themeCSS': '.nodeLabel, .cluster-label, .nodeLabel p, .cluster-label p { font-weight: 700 !important; }'}}%%
flowchart LR
    Q["Question:<br/>'Can I bring my dog inside?'"] --> QE["Embed вопроса<br/>(вектор 768-d)"]
    QE --> S["3. Search<br/>Cosine similarity<br/>против всех чанков"]
    IDX[("Векторы чанков")] --> S
    S --> TOP["Top-3 чанка<br/>(Dog policy, Opening hours,<br/>Closing checklist)"]
    TOP --> P["4. Prompt<br/>Контекст + Вопрос"]
    Q --> P
    P --> LLM["LLM (qwen3:4b-instruct)"]
    LLM --> OUT["'No, dogs are only<br/>allowed on the patio.'"]

    classDef question fill:#dbeafe,stroke:#2563eb,color:#000000,font-weight:bold
    classDef step fill:#fef3c7,stroke:#d97706,color:#000000,font-weight:bold
    classDef store fill:#ccfbf1,stroke:#0d9488,color:#000000,font-weight:bold
    classDef model fill:#ede9fe,stroke:#7c3aed,color:#000000,font-weight:bold
    classDef good fill:#dcfce7,stroke:#16a34a,color:#000000,font-weight:bold
    class Q question
    class QE,S,P step
    class IDX,TOP store
    class LLM model
    class OUT good
```

---

## 5. Поиск по косинусному сходству (Step 3)

Эмбеддинги раскладывают тексты в векторном пространстве так, чтобы близкие по смыслу фразы оказывались рядом (ближе к `1` = ближе по смыслу).

```mermaid
%%{init: {'themeVariables': {'primaryTextColor': '#000000', 'textColor': '#000000'}, 'themeCSS': '.nodeLabel, .cluster-label, .nodeLabel p, .cluster-label p { font-weight: 700 !important; }'}}%%
flowchart LR
    Q["Вопрос<br/>'Can I bring my dog inside?'"]

    subgraph TOP["Top-3: самые близкие по смыслу"]
        direction TB
        D["1. Dog policy"]
        H["2. Opening hours"]
        CL["3. Closing checklist"]
    end

    subgraph REST["Остальные чанки: дальше по смыслу"]
        direction TB
        PTO["Paid time off"]
        ESP["Espresso machine repair"]
        SW["Shift swaps"]
        WIFI["Wi-Fi password"]
        ABOUT["About Byte Bistro"]
        PERKS["Staff perks"]
        LATTE["Stack Overflow Latte"]
    end

    Q ==> D
    Q ==> H
    Q ==> CL
    Q -.-> REST

    classDef question fill:#dbeafe,stroke:#2563eb,stroke-width:3px,color:#000000,font-weight:bold
    classDef best fill:#bbf7d0,stroke:#15803d,stroke-width:3px,color:#000000,font-weight:bold
    classDef near fill:#fef9c3,stroke:#ca8a04,color:#000000,font-weight:bold
    classDef far fill:#f3f4f6,stroke:#9ca3af,color:#000000,font-weight:bold
    class Q question
    class D best
    class H,CL near
    class PTO,ESP,SW,WIFI,ABOUT,PERKS,LATTE far

    style TOP fill:#f0fdf4,stroke:#16a34a,color:#000000,font-weight:bold
    style REST fill:#f9fafb,stroke:#9ca3af,color:#000000,font-weight:bold
```

* **В коде:** если векторы чанков и вопроса уже L2-нормализованы, косинусное сходство — это просто скалярное произведение `doc_vecs @ q_vec`, сортировка по убыванию и срез `[:k]`.
* **Нюанс:** семантический поиск часто подтягивает соседние по теме куски (`Opening hours`, `Closing checklist`), поэтому в промпте важно явно требовать опираться только на контекст и признавать, если ответа нет.
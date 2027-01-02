# Запуск Ollama (`nomic-embed-text` + `qwen3:4b-instruct`) в Google Colab + ngrok

Инструкция для поднятия локального сервера **Ollama** на GPU в Google Colab и проброса его наружу через **ngrok** для использования в RAG-скрипте.

> **Важно:** Перед началом в Google Colab выбери среду выполнения с GPU (*Runtime → Change runtime type → T4 GPU*).

---

## Порядок запуска

1. Установка зависимостей, Ollama, запуск сервера и скачивание моделей
2. Проверка API и списка скачанных моделей
3. Прогрев (warmup) моделей в VRAM
4. Проброс порта `11434` через ngrok
5. *(Опционально)* Диагностика, если что-то зависло или отвалилось по таймауту

---

## Шаг 1. Установка, запуск сервера и скачивание моделей

**Что даёт:**
* Устанавливает `zstd` (нужен установщику Ollama для распаковки) и `pyngrok`.
* Ставит Ollama.
* Запускает `ollama serve` в фоне (`OLLAMA_HOST=0.0.0.0:11434` — слушает все интерфейсы, `OLLAMA_KEEP_ALIVE=-1` — не выгружает модели из памяти).
* Ждёт, пока поднимется HTTP API (`/api/tags`), и скачивает обе модели: `nomic-embed-text` (эмбеддинги) и `qwen3:4b-instruct` (чат).

```bash
%%bash
set -e

# 1. Ставим zstd и pyngrok
apt-get update -qq && apt-get install -y -qq zstd
pip install -q pyngrok

# 2. Устанавливаем Ollama
curl -fsSL https://ollama.com/install.sh | sh

# 3. Запускаем сервер в фоне и ждём готовности API
nohup env OLLAMA_HOST=0.0.0.0:11434 OLLAMA_KEEP_ALIVE=-1 ollama serve > /tmp/ollama.log 2>&1 &
for i in $(seq 1 15); do
  if curl -sf http://127.0.0.1:11434/api/tags > /dev/null; then
    break
  fi
  sleep 1
done

# 4. Скачиваем модели
ollama pull nomic-embed-text
ollama pull qwen3:4b-instruct
```

---

## Шаг 2. Проверка API и скачанных моделей

**Что даёт:**
* Убеждается, что `ollama serve` жив и отвечает по локальному API.
* Выводит список моделей в `ollama list` с их размерами и ID.

```bash
%%bash
curl -sf http://127.0.0.1:11434/api/tags | head -c 500
echo ""
ollama list
```

---

## Шаг 3. Прогрев (warmup) моделей в VRAM

**Что даёт:**
* Заранее загружает обе модели в видеопамять Tesla T4 **внутри Colab**, чтобы первый запрос через ngrok не упал с `httpx.ReadTimeout` / `499`.
* В конце `ollama ps` показывает, что обе модели сидят на `100% GPU` со статусом `UNTIL: Forever`.

```bash
%%bash
# Даём моделям загрузиться в VRAM без таймаута ngrok
curl -s -X POST http://127.0.0.1:11434/api/embed \
  -H "Content-Type: application/json" \
  -d '{"model":"nomic-embed-text","input":["warmup"]}' > /dev/null

curl -s -X POST http://127.0.0.1:11434/api/chat \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen3:4b-instruct","stream":false,"messages":[{"role":"user","content":"hi"}]}' > /dev/null

ollama ps
```

---

## Шаг 4. Проброс порта через ngrok

**Что даёт:**
* Закрывает старые туннели в сессии (`ngrok.kill()`).
* Поднимает новый HTTPS-туннель на порт `11434` и печатает публичный URL (`OLLAMA_HOST`), который нужно подставить в `rag_example.py`.

> Если запускаешь в **чистом** рантайме, где токен ещё не сохранён в `/root/.config/ngrok/ngrok.yml`, один раз раскомментируй `ngrok.set_auth_token(...)`.

```python
from pyngrok import ngrok

ngrok.kill()
# ngrok.set_auth_token("ТВОЙ_ТОКЕН_NGROK")
tunnel = ngrok.connect(11434)
print("OLLAMA_HOST =", tunnel.public_url)
```

---

## Шаг 5 (Опционально). Диагностика, если запросы зависают

**Что даёт:**
* Проверяет, доступна ли GPU (`nvidia-smi`).
* Показывает, жив ли процесс `ollama serve`.
* Выводит последние 30 строк лога `/tmp/ollama.log` (ошибки загрузки, 499, нехватка памяти и т. д.).

```bash
%%bash
nvidia-smi || echo "NO GPU"
ps aux | grep ollama
tail -n 30 /tmp/ollama.log
```
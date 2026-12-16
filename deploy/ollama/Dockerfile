# Учебный пример. Выполнить из корня CO-RAG:
# docker build -t corag-ollama:demo deploy/ollama
# docker run -d --name ollama-demo --gpus all -p 127.0.0.1:11435:11434 -v ollama-demo:/home/ollama/.ollama corag-ollama:demo
# docker exec ollama-demo ollama list
# curl http://127.0.0.1:11435/api/tags
# docker rm -f ollama-demo

# FROM задаёт базовый образ. Берём ту же версию сервера, что и в ЛР5.
FROM ollama/ollama:0.40.8

# RUN выполняется при сборке. Подготовим каталог для ключей и моделей.
RUN groupadd --gid 10001 ollama \
    && useradd --uid 10001 --gid ollama --create-home ollama \
    && install -d -o ollama -g ollama /home/ollama/.ollama

# USER задаёт пользователя, от которого запускаются сервер и проверка здоровья.
USER ollama

# ENV задаёт значения по умолчанию. Их можно переопределить через docker run -e.
# Сервер слушает интерфейсы контейнера. Контекст указан в токенах.
ENV HOME=/home/ollama \
    OLLAMA_HOST=0.0.0.0:11434 \
    OLLAMA_KEEP_ALIVE=30m \
    OLLAMA_CONTEXT_LENGTH=8192

# Именованный том из команды запуска сохраняет веса после удаления контейнера.
VOLUME ["/home/ollama/.ollama"]

# EXPOSE документирует внутренний порт. Порт на хосте выбирает флаг -p.
EXPOSE 11434

# Даже пустой список моделей подтверждает доступность API.
# В полном стеке загрузку нужной модели выполняет отдельный сервис llm-init.
HEALTHCHECK --interval=10s --timeout=5s --retries=6 \
    CMD ["/bin/ollama", "list"]

# По умолчанию Docker запускает /bin/ollama serve.
# Аргументы после имени образа заменяют CMD, сохраняя ENTRYPOINT.
ENTRYPOINT ["/bin/ollama"]
CMD ["serve"]

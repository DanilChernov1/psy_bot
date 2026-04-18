FROM python:3.11-slim

WORKDIR /app

# Устанавливаем зависимости отдельным слоем — кешируется при неизменном requirements.txt
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# База данных хранится в томе, чтобы не терять данные при пересборке
VOLUME ["/app/data"]

ENV DATABASE_URL=sqlite+aiosqlite:////app/data/psy_bot.db

CMD ["python", "main.py"]

FROM python:3.13-slim

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY meeting_notepad ./meeting_notepad
COPY examples ./examples

RUN pip install --no-cache-dir --no-deps -e .

EXPOSE 8765

CMD ["python", "-m", "meeting_notepad", "demo", "--host", "0.0.0.0", "--port", "8765", "--db", "/data/meeting_notepad.db"]

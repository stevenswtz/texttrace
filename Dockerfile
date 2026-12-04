FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TEXTTRACE_WORKSPACE_DB=/data/workspace.sqlite

WORKDIR /app

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY texttrace_server.py texttrace_cli.py writing_coach.py writing_report.py \
     document_input.py local_tools.py dataset.py model_io.py pilot_model.py \
     v3_model.py v33_runtime.py v37_runtime.py v38_runtime.py v50_runtime.py ./
COPY tt_next ./tt_next
COPY web_portal ./web_portal
COPY models ./models

RUN mkdir -p /data
EXPOSE 8080

CMD ["python", "texttrace_cli.py", "serve", "--host", "127.0.0.1", "--port", "8080", "--standard-preview"]

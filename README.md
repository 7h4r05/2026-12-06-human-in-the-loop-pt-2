# blog-2026-12-06-human-in-the-loop-pt-2

Code repository for the blog post [Human-in-the-loop part 2: Asynchronous approval](https://7h4r05.github.io/ai/agentic/architecture/python/2026/12/06/human-in-the-loop-pt-2.html).

Two console applications that communicate through RabbitMQ. The SQL generator
turns a request into a SQLite statement with a local Ollama model, classifies
its risk with `sqlglot` and sends risky statements for review. The approval app
shows the whole conversation behind a request and accepts or rejects it.
Rejected requests can be revised later without losing the original question.
The post describes the design and the code.

## Run

Prerequisites: Python 3 (tested with 3.14), Docker and
[Ollama](https://ollama.com) with the model pulled
(`ollama pull qwen2.5-coder:7b`).

Start RabbitMQ and install the dependencies:

```bash
docker compose up -d
python3 -m venv .venv
source .venv/bin/activate
pip install -r human-in-the-loop/requirements.txt
```

Run each application in its own terminal, with the virtual environment
activated:

```bash
cd human-in-the-loop
PYTHONPATH=. python apps/sql-generator/main.py
```

```bash
cd human-in-the-loop
PYTHONPATH=. python apps/approval/main.py
```

In the SQL generator, type a request or `/inbox` to revise or discard rejected
requests. In the approval app, type `/pending` to review open requests. The
RabbitMQ management UI is available at http://localhost:15672 (`guest`/`guest`).

Both SQLite databases are created in `human-in-the-loop/database/` on the first
run: `shop.db` from `shop_schema.sql` and `seed.sql`, and `hitl.db` from
`hitl_schema.sql`. Delete them to start from scratch.

The model and the Ollama address can be changed with the `OLLAMA_MODEL` and
`OLLAMA_URL` environment variables, and the broker address with `RABBITMQ_URL`.
The RabbitMQ credentials in `docker-compose.yml` can be set with
`RABBITMQ_USER` and `RABBITMQ_PASSWORD`.

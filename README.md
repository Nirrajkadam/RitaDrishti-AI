# RitaDrishti-AI

[![CI status](https://github.com/Nirrajkadam/RitaDrishti-AI/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Nirrajkadam/RitaDrishti-AI/actions/workflows/ci.yml)

**Review analysis with FastAPI, PostgreSQL and Next.js**

RitaDrishti accepts a company review, masks sensitive text and scores the review for sentiment and signs of manipulation. It saves the review and its analysis together so a reader can retrieve both by review ID.

[Review endpoint](backend/app/api/v1/endpoints/reviews.py) · [Database writes](backend/app/db/repositories.py) · [Integration tests](backend/tests/test_reviews_api.py) · [Model card](backend/app/ml/models/MODEL_CARD.md)

## Follow one review

An authenticated client submits a review for an existing company to `POST /api/v1/reviews/analyze`. This excerpt from the integration test shows how the [sanitizer](backend/app/core/sanitizer.py) changes the text before scoring and storage.

| Stage | Text excerpt |
| --- | --- |
| Submitted | `Contact john.doe@example.com for discounts.` |
| Stored in both `raw_text` and `cleaned_text` | `Contact [EMAIL REDACTED] for discounts.` |

1. **Validate and redact.** The API checks the company ID and accepts ratings from 1 to 5. It masks text matching email, phone, card number and US Social Security number patterns.
2. **Score.** The [scikit-learn pipeline](backend/app/ml/fake_review_engine.py) combines TF-IDF features with signals such as repeated punctuation and rating extremity. A score of 0.5 or higher sets `is_suspicious`. The [sentiment engine](backend/app/ml/sentiment_engine.py) calculates a separate sentiment score and label.
3. **Write and retrieve.** SQLAlchemy writes both records in one transaction. The API returns HTTP 201 with `review` and `analysis` objects. Use `GET /api/v1/reviews/{review_id}` to fetch the stored pair.

### Model limits

The baseline uses a small seed dataset for testing the pipeline. Treat a flag as a reason to review the text. The model card describes the training data and its limits.

The optional [ONNX path](backend/app/ml/onnx_engine.py) reports the active execution provider. The bundled [model files](backend/app/ml/artifacts/onnx/checksums.sha256) share the same checksum. They support integration testing only. CPU tests do not establish Snapdragon NPU performance or model accuracy.

## Run locally

Use Docker Compose v2 and OpenSSL. For a fresh local database, generate credentials once and keep them in the same terminal session for subsequent starts.

```bash
git clone https://github.com/Nirrajkadam/RitaDrishti-AI.git
cd RitaDrishti-AI
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
export JWT_SECRET="$(openssl rand -hex 32)"
docker compose -f compose.yaml up -d --build --wait postgres backend frontend
curl --fail http://localhost:8000/readyz
```

Open the [web app](http://localhost:3000) or [interactive API docs](http://localhost:8000/docs). The backend runs Alembic migrations on startup. The [default stack](compose.yaml) runs without Qdrant, Ollama or a dedicated accelerator.

Run `docker compose -f compose.yaml down` to stop the services and keep the database volume.

## Run the backend tests

Use Python 3.11 from the repository root. The [test fixtures](backend/tests/conftest.py) drop tables after each test. Use a disposable database.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.txt
export APP_ENV=testing
export DATABASE_URL="sqlite+aiosqlite:///./ritadrishti-tests.db"
python -m pytest backend/tests/test_reviews_api.py backend/tests/test_snapdragon.py -v
```

[GitHub Actions](.github/workflows/ci.yml) runs the full backend suite with PostgreSQL 16 and an 85% coverage threshold including branches. Separate jobs audit and build the frontend and check that the Compose services start.

[MIT license](LICENSE) · [Niraj Kadam](https://github.com/Nirrajkadam)

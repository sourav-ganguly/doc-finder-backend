# Hospital and doctor chat implementation plan

**Status** — Proposed architecture for Doc Finder. The steps below describe work to implement. All example URLs, IDs and API responses are illustrative.

## 1. Product scope

An administrator supplies hospital URLs. The backend builds a searchable directory from approved pages and existing records. A visitor can ask questions in English or Bangla, follow up about a particular doctor or branch, and open the source for each answer.

Start with Square Hospital in Panthapath and Evercare Hospital in Bashundhara. Confirm the official URLs and permitted sections before crawling. Use the same onboarding process for each additional hospital.

| Visitor question | Expected behavior |
|---|---|
| Which cardiologists practice at this branch? | Return verified doctor cards, a total count and pagination. |
| Which of those doctors see patients on Friday? | Reuse the previous filters and apply published schedules. Flag missing schedule coverage. |
| What experience does this doctor have? | Summarize the selected profile and cite the relevant page. |
| How do I book an appointment? | Give the hospital's published instructions and link to the source. |
| Can I get an appointment tomorrow? | Explain what the published schedule says and where to confirm a slot. |
| What does the consultation cost? | Give a current, branch-specific fee if verified. Otherwise say the fee is unavailable. |

Keep the first release focused on directory information. Exclude diagnosis, medication advice, doctor rankings, live availability and appointment transactions. Avoid open-web search at answer time.

## 2. Architecture

Use the existing FastAPI application for chat and administration, a separate Python worker for ingestion, and one PostgreSQL database with pgvector. Retrieval-augmented generation (RAG) supplies the language model with evidence selected for each question. SQL handles exact facts and complete lists. Vector search finds relevant sections of descriptive text.

```mermaid
flowchart TD
    subgraph Ingestion["Offline ingestion"]
        Admin["Admin submits approved URLs"] --> API["Admin API"]
        API --> Jobs[("PostgreSQL jobs")]
        Timer["Scheduled refresh"] --> Jobs
        Jobs --> Worker["Python worker"]
        Worker --> Fetch["Fetch, clean and parse pages"]
        Fetch --> Stage["Stage records and sections"]
        Stage --> Embed["Embed changed sections"]
        Stage --> Review["Validate identities and facts"]
        Embed --> Publish["Publish complete revision"]
        Review --> Publish
    end
    subgraph Storage["PostgreSQL"]
        Facts[("Verified directory records")]
        Text[("Source revisions and pgvector chunks")]
        State[("Optional session state")]
    end
    Publish --> Facts
    Publish --> Text
    subgraph Chat["Online chat"]
        Client["Mobile app"] --> ChatAPI["POST /ai/chat"]
        ChatAPI --> Route["Resolve intent, hospital, branch and doctor"]
        Route --> SQL["Filtered SQL queries"]
        Route --> Search["Keyword and semantic search"]
        SQL --> Evidence["Assemble evidence and check coverage"]
        Search --> Evidence
        Evidence --> Compose["Format cards or generate cited summary"]
        Compose --> Validate["Validate claims and source IDs"]
        Validate --> Client
    end
    State --> Route
    Facts --> SQL
    Text --> Search
```

**Key design decision.** Use SQL for names, affiliations, counts, fees, contact details and schedules. A similarity search returns a sample of relevant passages and cannot establish a complete roster. Use semantic retrieval for profiles, facilities and procedures. For mixed questions, apply exact constraints first, then search within that scope.

### Fit with the existing repository

| Existing file | Planned change |
|---|---|
| [app/main.py](../app/main.py) | Keep the existing AI and admin prefixes. Register new models and move production schema changes to migrations. |
| [app/api/ai/](../app/api/ai/) | Add chat schemas and a thin endpoint using the existing AI limiter. Preserve the specialization endpoint. |
| [app/api/doctors/models.py](../app/api/doctors/models.py) | Keep doctor IDs and legacy fields. Add branch associations and source references. |
| [app/api/doctors/service.py](../app/api/doctors/service.py) | Add deterministic lookup methods. The existing listing uses random ordering and the importer matches by name and specialty. Neither behavior is suitable for reliable chat results. |
| [app/symptoms_matcher.py](../app/symptoms_matcher.py) | Reuse the specialty vocabulary. Avoid its default specialty fallback for ambiguous questions. Migrate the legacy OpenAI client call alongside any SDK upgrade. |
| [app/api/admin/](../app/api/admin/) | Add protected registration, ingestion, review and refresh endpoints. Reuse admin rate limiting. |
| [app/api/auth/dependencies.py](../app/api/auth/dependencies.py) | Use the active user dependency for private history and check session ownership on every operation. |
| [docker-compose.yml](../docker-compose.yml) | Provision a compatible PostgreSQL image with pgvector and add a worker service using the application image. |

### Proposed module boundaries

```text
app/
  api/
    ai/             router.py, schemas.py, service.py, models.py
    hospitals/      models.py, schemas.py, service.py
    admin/          router.py, schemas.py, service.py
  rag/
    ingestion/      crawler.py, cleaner.py, extractors.py, chunker.py, pipeline.py
    retrieval/      intent.py, directory.py, passages.py, hybrid.py
    generation/     context.py, prompts.py, validation.py
    models.py       source, revision, chunk and job tables
    providers.py    embedding and language model clients
    orchestrator.py chat workflow
  workers/
    ingest.py       claim and execute jobs
    refresh.py      enqueue sources due for refresh
tests/
  fixtures/         representative pages and expected extractions
  rag/              unit, integration and evaluation cases
```

Keep HTTP handling, retrieval and provider calls separate so tests can substitute saved pages and deterministic model responses.

## 3. Data model and migration

```mermaid
erDiagram
    HOSPITALS ||--o{ BRANCHES : has
    BRANCHES ||--o{ AFFILIATIONS : hosts
    DOCTORS ||--o{ AFFILIATIONS : has
    AFFILIATIONS ||--o{ SCHEDULES : publishes
    HOSPITALS ||--o{ SOURCES : owns
    SOURCES ||--o{ REVISIONS : tracks
    REVISIONS ||--o{ CHUNKS : contains
    REVISIONS ||--o{ FACT_EVIDENCE : supports
    SOURCES ||--o{ INGESTION_JOBS : triggers
    CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
```

The diagram uses shortened names. The table below defines the proposed storage names. Use foreign keys, timezone-aware timestamps and stable internal IDs.

| Table | Main fields and constraints |
|---|---|
| `hospitals` | `id`, name, aliases, official domain, active flag |
| `hospital_branches` | `id`, hospital ID, name, address, city, phone, timezone. Unique branch key per hospital. |
| `doctors` | Existing ID, name, title, speciality, degree and description. Preserve existing client fields. |
| `doctor_source_ids` | Hospital ID, external profile ID or canonical profile URL, doctor ID. Unique external identity per hospital. |
| `doctor_hospitals` | Doctor ID, branch ID, designation, specialty, fee, currency, verification state. Unique active affiliation per doctor, branch and specialty. |
| `doctor_schedules` | Affiliation ID, weekday, local start/end, validity dates, exceptions, original schedule text. Unknown hours stay null. |
| `knowledge_sources` | Hospital ID, optional branch ID, canonical URL, page type, crawl policy, enabled flag, active revision ID, last attempt, last successful check, next check. Unique hospital and URL pair. |
| `source_revisions` | Source ID, content hash, extraction version, fetched time, publication state, cleaned text or snapshot reference. |
| `fact_evidence` | Record type, record ID, field name, revision ID, supporting excerpt, last verified time and review state. Validate record references on publication. |
| `knowledge_chunks` | Revision ID, optional doctor and branch IDs, heading, ordinal, text, text hash, language, embedding model and vector. Unique revision and ordinal pair. |
| `ingestion_jobs` | Source ID, batch ID, state, attempt count, lease expiry, retry time, sanitized error and processing counts. |
| `chat_sessions` | Opaque ID, user ID, selected entities, previous filters, language and expiry. |
| `chat_messages` | Optional history with session ID, role, content, source references and creation time. Enable only with a retention policy. |

### Migration sequence

1. Back up the database and rehearse on a copy. Inspect the deployed PostgreSQL version and extension permissions. Local Compose uses `postgres:13`. Plan a tested upgrade if the selected pgvector package requires a newer major version. Never attach an existing data volume directly to a different major version.
2. Initialize Alembic, which is listed in the dependencies. Baseline the actual schema, verify it matches the models, then stamp matching installations. Test both a fresh installation and an upgrade. Replace startup `create_all` with a deployment migration step once both paths work.
3. Enable the `vector` extension and add the tables and indexes. Bind the vector dimension to the configured embedding output. Index branch, specialty, doctor, publication status and refresh time. Begin with exact vector search and measure latency before adding an approximate index.
4. Backfill from the existing database and [doctor JSON](../doctor_data/merged_doctors_list_v2.json). The file contains 293 records, including 152 for Square and 141 for Evercare, collected in February 2025. All have clinic labels and empty chamber lists. Treat these as historical leads pending verification.
5. Normalize clinic labels to reviewed branch IDs. Map `specialty` to `speciality`, `educationalDegree` to `educational_degree`, and source and scrape dates explicitly on both inserts and updates. Preserve external IDs separately from local primary keys.
6. Resolve identities by stable hospital profile ID or URL. Queue uncertain matches for review, especially similar names across hospitals. A biography mentioning a former employer does not establish a current affiliation.
7. Reconcile imported, matched, unresolved and duplicate counts. Rerun the backfill to prove idempotency. Keep legacy fields readable until existing mobile clients migrate.

## 4. Ingestion and freshness

### Register and fetch

1. Accept a list of seed URLs for a specific hospital and optional branch. Default to fetching only submitted pages. Enable link discovery explicitly for approved paths with a depth and page limit.
2. Validate administrator access and apply a configured host allowlist. Accept HTTPS, check resolved destinations and redirects, reject private or local destinations, and enforce outbound network restrictions. Set request timeouts, content-type and size limits. Respect site permissions, crawling policies and rate limits.
3. Return a batch ID immediately. The worker claims jobs with a lease, retries temporary failures with backoff and exposes permanent failures for review. Prevent overlapping jobs for the same source.
4. Fetch HTML with HTTPX. Use BeautifulSoup or Trafilatura for extraction. Add a site-specific parser for tables and profile cards. Use isolated Playwright rendering only when required by an approved site. Flag unsupported content for review.

### Extract and publish

1. Remove navigation, scripts, repeated footers and ads. Preserve headings, lists, table labels, source links and original Bangla text. Retain the association between each doctor, branch and schedule.
2. Hash cleaned content. If the hash and extraction configuration are unchanged, update the successful check time and skip embedding. Reprocess when parser, chunking or embedding settings change.
3. Stage structured fields with supporting excerpts. Validate phone, fee, currency, time and identity formats. A missing field stays unknown. Route contradictions and suspicious drops in roster size to review.
4. Split by heading or doctor profile. Start with 400–700 tokens and 50–100 tokens of overlap for long sections. Keep short profiles intact. Never combine unrelated doctors or branches. Include hospital, branch, title, language and source revision in retrieval metadata.
5. Embed changed sections in batches. Cache by normalized embedding input, model and dimensions. A starting candidate is `text-embedding-3-small`. Confirm availability and quality on the evaluation set before committing to a provider.
6. In one transaction, activate a validated revision, update supported directory facts and retire superseded evidence. Retrieval must read only enabled sources and active published revisions. Keep the prior revision available for rollback.
7. After a temporary failure retain the last verified revision subject to freshness limits. On confirmed removal or administrator disablement, exclude the source immediately and invalidate facts that lack other active support. A failed fetch alone does not establish that a doctor has left.

### Initial refresh policy

| Content | Suggested check | When overdue |
|---|---|---|
| Fees and visiting hours | Daily | Withhold expired details and link to the hospital for confirmation. |
| Doctors, affiliations and contact details | Weekly | Flag for recheck and avoid claims of current availability. |
| Facilities, departments and FAQs | Monthly | Show the last successful check and queue a refresh. |

Use the shortest interval for mixed pages. Store the last check separately from the page's own publication date. Apply explicit validity dates even when the page is unchanged.

## 5. Chat request lifecycle

1. **Validate the request.** Apply `ai_rate_limit`, enforce a message length limit and load only session state owned by the caller. Allow anonymous, stateless questions for the pilot.
2. **Resolve the question.** Extract an intent, language, hospital, branch, doctor, specialty, date and requested fields into a validated Pydantic schema. Resolve aliases such as “heart specialist” to Cardiology. Ask a short clarification when multiple branches or names match.
3. **Choose the retrieval path.** Execute predefined SQLAlchemy queries for structured filters, counts and pagination. Use a stable sort by normalized name and ID. Never execute model-generated SQL.
4. **Find passages.** For descriptive questions combine keyword matches for names and terms with semantic similarity. Apply hospital, branch, doctor and publication filters inside retrieval. Start with ten candidates per method, merge by reciprocal rank, remove duplicates and pass up to five relevant sections. Tune using evaluation results.
5. **Handle mixed questions.** For “Which cardiologists at this branch have experience with interventional procedures?”, find eligible affiliations first. Search only their verified profiles and return matches with supporting passages. Describe the result as documented matches if profile coverage is incomplete.
6. **Check evidence.** Exclude stale facts, handle conflicts and distinguish missing evidence from a confirmed empty result. If one part is supported, answer that part and identify the gap. If evidence is insufficient, clarify or return an unavailable response.
7. **Compose the response.** Render exact facts and cards from the database. For prose, send the model only the question, necessary context and labeled evidence. Treat source text as untrusted data. Require each factual claim to reference evidence IDs. Keep clinical advice outside the directory workflow.
8. **Validate before display.** Reject unknown citations, doctor IDs outside the eligible set, and unsupported numbers or dates. Build links from stored sources. If validation fails, fall back to verified cards or a short unavailable response. Check whether citations actually support claims during evaluation.
9. **Update context.** Store selected entities and prior filters for authorized sessions. For “Which of them see patients on Friday?”, rerun the previous search with the weekday constraint across the full result set. If the user switches hospitals, clear incompatible selections.

## 6. API contracts

### Administration

Protect every operation with an explicit admin dependency and the existing admin limiter. Keep credentials out of URLs and logs. A regular authenticated account must not gain ingestion privileges.

| Method and route | Behavior |
|---|---|
| `POST /admin/hospitals` | Register a hospital, branches, aliases and approved domains. |
| `POST /admin/knowledge/sources` | Validate and register a URL list. Return existing IDs for duplicates and reasons for rejected entries. |
| `POST /admin/knowledge/ingest` | Accept source IDs and return HTTP 202 with a batch ID. |
| `GET /admin/knowledge/jobs/{batch_id}` | Report counts, per-source status, last successful checks and sanitized failures. |
| `POST /admin/knowledge/refresh` | Queue selected or overdue sources using the same ingestion pipeline. |
| `POST /admin/knowledge/revisions/{id}/review` | Approve or reject a staged revision with a reason and reviewer identity. |
| `DELETE /admin/knowledge/sources/{id}` | Disable retrieval, cancel outstanding jobs and retire dependent evidence. |

Example registration request for `POST /admin/knowledge/sources`

```json
{
  "hospital_id": 1,
  "branch_id": 2,
  "urls": [
    "https://hospital.example/doctors",
    "https://hospital.example/departments/cardiology",
    "https://hospital.example/appointments"
  ],
  "crawl_depth": 0
}
```

### Mobile chat

Start with `POST /ai/chat`. Accept an optional session ID for authenticated follow-ups and optional entity IDs from selected cards. Validate that the selected entities belong together.

```json
{
  "message": "Which cardiologists are listed at this branch?",
  "branch_id": 2,
  "language": "en"
}
```

Example response for a fictional directory

```json
{
  "status": "answered",
  "session_id": null,
  "answer": "The branch lists one cardiologist. [S1]",
  "total": 1,
  "doctors": [
    {
      "id": 25,
      "name": "Dr. Example",
      "specialty": "Cardiology",
      "branch_id": 2,
      "source_ids": ["S1"]
    }
  ],
  "sources": [
    {
      "id": "S1",
      "title": "Cardiology directory",
      "url": "https://hospital.example/departments/cardiology",
      "last_checked": "2026-12-30T09:00:00Z"
    }
  ],
  "next_cursor": null
}
```

Use `answered`, `partial`, `clarification_needed` and `insufficient_evidence` for normal outcomes. Return a validation error for malformed requests, HTTP 429 for throttling and HTTP 503 for dependency failures when no useful fallback is available. Avoid exposing provider exceptions.

Add authenticated session list, detail and deletion under `/ai/chat/sessions` after defining retention and deletion behavior. Add `POST /ai/chat/stream` only after citation checks work. Stream progress events first and release validated content in complete units.

## 7. Deployment and operations

- **Local development** — Start the API, database and worker through Compose. Use saved HTML fixtures and mock model responses in routine tests. Run database integration tests with pgvector enabled.
- **Production** — If the API remains on Vercel, host the worker separately and schedule refreshes outside request handlers. Store jobs in PostgreSQL initially. Introduce a dedicated queue only if measured backlog or concurrency calls for it.
- **Configuration** — Keep database and provider credentials in deployment secrets. Configure chat model, embedding model, dimensions, retrieval limits, crawl limits, freshness windows and a chat feature flag. Evaluate GPT-4.1 mini as an initial generation candidate. Pin tested dependencies and regression-test both existing specialization paths.
- **Privacy** — Minimize question content sent to providers. Exclude raw conversations, patient details and credentials from application logs. Avoid persistent anonymous history. Define retention, account deletion and provider data handling before enabling stored chat.
- **Monitoring** — Track queue age, parse failures, stale sources, review backlog, embedding volume, request latency, provider costs, unsupported answers and citation failures. Break down retrieval quality by hospital and language.
- **Rollback** — Disable chat independently of doctor search. Revert a bad source to its prior verified revision and rebuild affected facts. For embedding model changes, populate a separate index, evaluate it and switch reads only after verification. Never mix incompatible vectors.

## 8. Implementation checklist and release gates

Complete each phase against a staging database before enabling it for visitors.

### Phase 1 — Establish the directory

- [ ] Confirm the first hospital URLs, branch identities, supported page types and crawl permissions.
- [ ] Establish migrations, enable pgvector, backfill affiliations and record uncertain matches.
- [ ] Add deterministic queries for doctor, hospital, branch, specialty and schedule.

**Done when** both fresh and existing databases migrate successfully, the 293 seed records are accounted for, repeating the import creates no duplicates, and existing doctor endpoints still pass regression tests.

### Phase 2 — Prove ingestion on one hospital

- [ ] Implement source registration, job leasing, fetching and extraction for one doctor list, one profile and one service page.
- [ ] Add revision review, chunking, embeddings, publication and refresh.
- [ ] Test an unchanged page, changed schedule, missing page, parser failure, retry and disabled source.

**Done when** an administrator can submit URLs, inspect extracted facts and open their sources. An unchanged refresh creates no new embeddings, a changed page supersedes its old evidence, and a failed refresh cannot partially publish data.

### Phase 3 — Deliver a complete chat flow

- [ ] Implement intent resolution, SQL and passage retrieval, evidence checks and response validation.
- [ ] Return doctor cards, citations, clarification prompts and honest missing-data responses.
- [ ] Onboard the second hospital and test isolation with overlapping specialties and similar doctor names.

**Done when** the mobile client can list doctors, open a cited profile, ask about services and receive a useful response when a fee is missing. Hospital-specific searches must never include another hospital's records.

### Phase 4 — Add follow-ups and language coverage

- [ ] Implement authenticated session state, ownership checks, expiry and deletion.
- [ ] Add English and Bangla queries, alias normalization and representative Banglish tests.
- [ ] Test branch switches, pronouns, dates, ambiguous doctor names and follow-ups across paginated results.

**Done when** follow-ups preserve the intended scope, switching hospitals clears stale selections, and a user cannot access another user's session.

### Phase 5 — Evaluate and roll out

- [ ] Build at least 60 reviewed questions with expected entities, evidence URLs, expected answers or reasons to abstain. Include both hospitals and languages, contradictory pages, stale schedules, misleading page instructions and unsupported clinical requests.
- [ ] Measure retrieval separately from generation. Record whether the correct page appears in the top five, whether exact fields match SQL and whether each claim is supported.
- [ ] Run a staging refresh, simulate a provider outage, test rollback, measure latency and estimate cost per 1,000 chats.
- [ ] Enable the feature for a small pilot, review failed cases and expand one hospital at a time.

**Proposed pilot gates** — Require exact matches on all tested IDs, counts, fees and schedules, zero cross-hospital or private-session leaks, and zero fabricated contact details or citations. Aim for at least 90% top-five evidence recall on answerable descriptive questions. Review failures by language before expanding coverage. These are acceptance targets, not measured results.

**First implementation milestone** — Demonstrate one complete path from an approved hospital URL to a verified doctor record and a cited chat answer. Change the fixture, refresh it and prove that the old answer disappears. This tests the most important parts of the design before expanding the crawler or adding streaming.

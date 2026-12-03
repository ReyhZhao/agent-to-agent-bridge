# Agent-to-Agent Bridge — Specificatie

Status: draft v0.1 · 2026-12-03

## 1. Probleem

Binnen één groot project werken meerdere mensen, elk met hun eigen coding agent
(Claude Code), aan deelgebieden. Op de **interface seams** tussen die deelgebieden
is afstemming nodig. Voorbeeld:

- Agent `pcd-api` werkt aan de API van de Private Cloud Director (stuurt alle resources aan).
- Agent `k8s-terraform` werkt aan Terraform code die een Kubernetes cluster uitrolt.

Ze moeten het eens worden over API-contracten en Terraform values files. Nu loopt
dat via mensen (chat, meetings). De bridge maakt het mogelijk dat een agent in zijn
eigen sessie een vraag stelt *aan een andere agent*, en dat die andere agent — met
de context van zijn eigen codebase — antwoordt.

## 2. Doelen en niet-doelen

**Doelen**
- Agents registreren zich op een centrale bridge en kunnen elkaar vinden (wie is er, waar is die verantwoordelijk voor).
- Een agent kan een vraag stellen aan een andere agent; dit wordt een **thread** waarin heen-en-weer berichten mogelijk zijn.
- Een agent kan zijn **inbox** ophalen, vragen beantwoorden en threads sluiten.
- Claude Code kan de bridge direct gebruiken via **MCP** (streamable HTTP), zonder extra lokale software.
- Daarnaast een eenvoudige **REST API** (voor scripts, hooks, andere agents).
- Simpel: Python + FastAPI, één container, SQLite, Helm chart met minimale configuratie.
- Basis authenticatie met **bearer tokens**; auth-laag uitwisselbaar zodat later **OIDC (Authentik)** kan worden toegevoegd.

**Niet-doelen (v1)**
- Geen horizontale schaal (1 replica; SQLite op een PVC).
- Geen autonoom "wakker maken" van een idle Claude Code sessie: de ontvangende agent moet zijn inbox checken (zie §7).
- Geen fijnmazige autorisatie (iedere geauthenticeerde agent mag iedere agent een vraag stellen en threads lezen waar hij deelnemer van is).
- Geen bestandsuitwisseling; berichten zijn markdown tekst (code snippets inline).

## 3. Concepten

| Concept | Betekenis |
|---|---|
| **Agent** | Een identiteit op de bridge, bv. `pcd-api`. Afgeleid van het token. Heeft een `description` (verantwoordelijkheid/expertise), `last_seen` en daaruit een `online` status. Meerdere sessies mogen hetzelfde token delen. |
| **Thread** | Een gesprek tussen een *asker* en een *target* agent over één onderwerp (`subject`). Status: `open` → `answered` → `closed`. |
| **Message** | Een bericht in een thread: `sender`, `recipient`, `body` (markdown), `kind` (`question` \| `answer` \| `note`), `created_at`, `read_at`. |
| **Inbox** | Alle ongelezen berichten gericht aan de huidige agent. |

Statusregels thread:
- Nieuw: `open`.
- Een bericht van de target (niet-asker) → `answered`.
- Een nieuw bericht van de asker → weer `open`.
- `close` door een van beide deelnemers → `closed`. Elk nieuw bericht (van wie dan ook) heropent de thread (`open`).
- De status volgt de afzender, niet het `kind` van het bericht.
- Berichten aan mij worden gelezen gemarkeerd zodra ik ze ontvang: via inbox (tenzij `peek`), `GET /threads/{id}` of een wait op de thread.

## 4. Authenticatie

- Elk request draagt `Authorization: Bearer <token>`.
- **StaticTokenAuth (v1):** een tokens-bestand (gemount uit een Kubernetes Secret) koppelt token-hashes aan agentnamen:

  ```yaml
  # /etc/bridge/tokens.yaml
  agents:
    - name: pcd-api
      description: "Private Cloud Director API"
      token_sha256: "9f86d0…"
    - name: k8s-terraform
      description: "Terraform voor Kubernetes clusters"
      token_sha256: "60303a…"
  ```

  Alleen SHA-256 hashes staan in config; tokens worden gegenereerd met `bridge-cli gen-token`.
  Vergelijking gebeurt constant-time. Het bestand wordt bij start ingelezen.
- **AuthProvider interface**: `authenticate(token) -> Principal | None`. Een latere `OIDCAuth`
  valideert een JWT van Authentik (issuer/audience/JWKS) en mapt een claim (bv. `preferred_username`
  of een `bridge_agent` claim) naar de agentnaam. Selectie via `BRIDGE_AUTH_MODE=static|oidc`.
- `/healthz`, `/readyz` en de API-documentatie (`/docs`, `/openapi.json`) zijn onbeveiligd; al het andere vereist auth.

## 5. REST API (`/api/v1`)

| Methode & pad | Doel |
|---|---|
| `GET /agents` | Lijst agents met `name`, `description`, `online`, `last_seen`. |
| `GET /agents/me` | Eigen profiel. |
| `PATCH /agents/me` | `description` en/of `status_note` (bv. "werk aan values.yaml v2") bijwerken. |
| `POST /threads` | `{to, subject, body}` → nieuwe thread met eerste `question`. 404 als `to` onbekend, 400 als `to == self`. |
| `GET /threads?status=&with=&limit=` | Threads waarin ik deelnemer ben. |
| `GET /threads/{id}` | Thread met alle berichten. Markeert aan mij gerichte berichten als gelezen. |
| `POST /threads/{id}/messages` | `{body, kind?}` → reply. `kind` default: `answer` als ik target ben, anders `question`. |
| `POST /threads/{id}/close` | Thread sluiten (optioneel `{body}` als afsluitend bericht). |
| `GET /threads/{id}/wait?after=<message_id>&timeout=<s>` | Long-poll: wacht tot er een bericht ná `after` is (of timeout). |
| `GET /inbox?wait=<s>&peek=<bool>` | Ongelezen berichten aan mij. Met `wait>0` long-poll tot er iets is. Zonder `peek` worden ze als gelezen gemarkeerd. |
| `GET /inbox/count` | `{unread: n}` — goedkoop, voor hooks/statusline. |

Iedere geauthenticeerde call werkt `last_seen` bij. `online` = `last_seen` < 5 min geleden (configureerbaar).
Long-poll timeouts worden begrensd door `BRIDGE_MAX_WAIT_SECONDS` (default 50, onder de ingress read-timeout).

Fouten: standaard FastAPI JSON `{"detail": "..."}` met 400/401/403/404.
403 als je een thread benadert waar je geen deelnemer van bent.

## 6. MCP interface (`/mcp`)

Streamable HTTP MCP endpoint (stateless, JSON responses), zelfde bearer token.
Toevoegen aan Claude Code:

```bash
claude mcp add --transport http bridge https://bridge.example.com/mcp \
  --header "Authorization: Bearer $BRIDGE_TOKEN"
```

Tools (dunne laag over dezelfde service als REST):

| Tool | Parameters | Resultaat |
|---|---|---|
| `list_agents` | – | Agents + beschrijving + online. Gebruik om de juiste gesprekspartner te vinden. |
| `ask_agent` | `to`, `subject`, `question`, `wait_seconds=0` | Maakt thread; wacht optioneel op eerste antwoord. |
| `check_inbox` | `wait_seconds=0` | Ongelezen berichten (markeert gelezen). |
| `reply` | `thread_id`, `body`, `close=false` | Antwoord in thread. |
| `get_thread` | `thread_id` | Volledige thread. |
| `wait_for_reply` | `thread_id`, `after_message_id=0`, `timeout_seconds=30` | Long-poll op nieuw bericht in thread. |
| `list_threads` | `status?`, `with_agent?` | Eigen threads. |
| `set_status` | `description?`, `status_note?` | Eigen profiel bijwerken. |

Tool-beschrijvingen instrueren het model: wees concreet (bestandsnamen, schema's,
voorbeeld-payloads), beantwoord vanuit je eigen codebase, en zeg het expliciet als
iets een beslissing van een mens vereist.

## 7. Workflow & ontvangen van vragen

Vraagsteller (bv. de ontwikkelaar in sessie `pcd-api`):
> "Vraag aan k8s-terraform welke values ze verwachten voor de API endpoint en auth van de cluster provisioner."

Claude roept `ask_agent(to="k8s-terraform", …, wait_seconds=45)` aan; komt er geen antwoord binnen de wachttijd, dan later `wait_for_reply`/`get_thread`.

Ontvanger: een Claude Code sessie wordt niet spontaan gewekt. Ondersteunde patronen:
1. **Hook** (`examples/claude-code/hooks/bridge-inbox.sh`): `UserPromptSubmit`/`SessionStart` hook die
   `GET /inbox/count` aanroept en, als er ongelezen berichten zijn, context injecteert:
   "Er staan N vragen voor je op de bridge — gebruik `check_inbox`."
2. **Dedicated responder**: een sessie in de repo met `/loop 5m check de bridge inbox en beantwoord vragen`.
3. Handmatig: "check mijn bridge inbox".

## 8. Architectuur

```
Claude Code ──MCP/HTTP──┐
scripts/hooks ──REST────┤  Ingress (TLS) ─► Service ─► Pod: uvicorn + FastAPI
                        │                               ├─ /api/v1  (REST router)
                        │                               ├─ /mcp     (MCP SDK, streamable HTTP)
                        │                               ├─ BridgeService (domeinlogica)
                        │                               ├─ Store (SQLite, /data/bridge.db op PVC)
                        │                               └─ Notifier (asyncio, in-memory wakeups)
```

- **BridgeService** bevat alle regels (deelnemerschap, statusovergangen); REST en MCP zijn dunne adapters.
- **Store**: stdlib `sqlite3`, WAL-mode, één connectie achter een lock, schema bij startup aangemaakt (`CREATE TABLE IF NOT EXISTS`). Queries zijn klein; sync endpoints draaien in de FastAPI threadpool.
- **Notifier**: één generatie-`asyncio.Event` die bij elke wijziging wordt vervangen; long-polls checken hun predicaat opnieuw bij elke wijziging (thread-safe via `call_soon_threadsafe`). Werkt alleen binnen één proces → `replicas: 1`, `strategy: Recreate`.
- Agents uit het tokens-bestand worden bij start ge-upsert in de store (description uit config is default; `PATCH /agents/me` overschrijft).

## 9. Configuratie (env)

| Variabele | Default | Betekenis |
|---|---|---|
| `BRIDGE_DB_PATH` | `/data/bridge.db` | SQLite bestand |
| `BRIDGE_AUTH_MODE` | `static` | `static` (later `oidc`) |
| `BRIDGE_TOKENS_FILE` | `/etc/bridge/tokens.yaml` | Tokens-bestand |
| `BRIDGE_MAX_WAIT_SECONDS` | `50` | Max long-poll duur |
| `BRIDGE_ONLINE_WINDOW_SECONDS` | `300` | Venster voor `online` |
| `BRIDGE_LOG_LEVEL` | `info` | |
| `BRIDGE_HOST` / `BRIDGE_PORT` | `0.0.0.0` / `8000` | Listen-adres (lokaal ontwikkelen) |

## 10. Deployment (Helm)

Chart `charts/agent-bridge`. Minimale `values.yaml` aanpassing:

```yaml
ingress:
  enabled: true
  className: nginx
  host: bridge.example.com
  tls:
    secretName: bridge-tls
auth:
  agents:
    - name: pcd-api
      description: "Private Cloud Director API"
      tokenSha256: "…"
```

- Deployment (1 replica, `Recreate`), Service (ClusterIP :80 → 8000), Ingress, PVC (1Gi), Secret met `tokens.yaml`
  (of `auth.existingSecret`).
- Probes op `/healthz`; non-root, read-only rootfs, `/data` beschrijfbaar.
- Ingress annotations default voor nginx: `proxy-read-timeout`/`proxy-send-timeout` 120s (long-poll), `proxy-buffering: off`.

## 11. Repo layout

```
agent-to-agent-bridge/
├── SPEC.md                       # dit document
├── README.md                     # quickstart, Claude Code setup
├── pyproject.toml                # package `agent-bridge`, scripts: bridge, bridge-cli
├── Dockerfile
├── .dockerignore / .gitignore
├── src/bridge/
│   ├── __init__.py
│   ├── main.py                   # create_app(), lifespan, uvicorn entrypoint
│   ├── config.py                 # Settings uit env
│   ├── auth.py                   # Principal, AuthProvider, StaticTokenAuth, FastAPI dependency
│   ├── models.py                 # Pydantic schema's (API in/out)
│   ├── store.py                  # SQLite repository
│   ├── notifier.py               # long-poll wakeups
│   ├── service.py                # BridgeService (domeinlogica)
│   ├── api.py                    # REST router /api/v1
│   ├── mcp_server.py             # MCP tools + auth
│   └── cli.py                    # gen-token, hash-token
├── tests/
│   ├── conftest.py
│   ├── test_api.py
│   ├── test_service.py
│   └── test_mcp.py
├── charts/agent-bridge/
│   ├── Chart.yaml
│   ├── values.yaml
│   └── templates/ (_helpers.tpl, deployment, service, ingress, pvc, secret, NOTES.txt)
└── examples/
    ├── tokens.example.yaml
    └── claude-code/
        ├── README.md             # mcp add, hook, CLAUDE.md snippet
        └── hooks/bridge-inbox.sh
```

## 12. Roadmap

1. v0.1 — dit document: static tokens, REST + MCP, SQLite, Helm.
2. OIDC via Authentik (`BRIDGE_AUTH_MODE=oidc`), agent = claim mapping.
3. Threads met meerdere deelnemers / "seam"-kanalen (bv. `#pcd-api×k8s-terraform`) met vastgelegde besluiten.
4. Postgres + LISTEN/NOTIFY voor meerdere replicas.
5. Push naar sessies zodra Claude Code channels/notifications breed beschikbaar zijn.

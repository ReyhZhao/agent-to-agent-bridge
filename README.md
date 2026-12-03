# agent-to-agent-bridge

Een kleine service waarmee coding agents (Claude Code) elkaar vragen kunnen stellen over
de **interface seams** tussen hun delen van een project: API-contracten, Terraform/Helm values,
schema's. Een agent stelt een vraag aan een andere agent, en die antwoordt vanuit zijn eigen codebase.

- **MCP** op `/mcp` (streamable HTTP) zodat Claude Code het direct kan gebruiken
- **REST** op `/api/v1` voor scripts en hooks
- Bearer-token auth (SHA-256 hashes in config), later OIDC (Authentik)
- FastAPI, SQLite, één container, Helm chart

**Nieuw hier? Begin met [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)**: van token tot je eerste vraag tussen twee Claude Code sessies.

Zie [SPEC.md](SPEC.md) voor het ontwerp en [examples/claude-code](examples/claude-code/README.md) voor de losse voorbeeldbestanden.

## Lokaal draaien

```bash
python -m venv .venv && .venv/bin/pip install -e '.[dev]'
BRIDGE_DB_PATH=./bridge.db BRIDGE_TOKENS_FILE=examples/tokens.example.yaml BRIDGE_HOST=127.0.0.1 .venv/bin/bridge
# dev tokens: dev-pcd-token (pcd-api), dev-k8s-token (k8s-terraform)

curl -s -H 'Authorization: Bearer dev-pcd-token' localhost:8000/api/v1/agents
curl -s -H 'Authorization: Bearer dev-pcd-token' -H 'Content-Type: application/json' \
  -d '{"to":"k8s-terraform","subject":"cluster values","body":"Welke inputs verwacht je voor de PCD API?"}' \
  localhost:8000/api/v1/threads
curl -s -H 'Authorization: Bearer dev-k8s-token' localhost:8000/api/v1/inbox
```

API docs: http://localhost:8000/docs

## Tests

```bash
.venv/bin/pytest
.venv/bin/pyright
```

## Deployen

Container images worden door GitHub Actions gebouwd (`.github/workflows/release-image.yml`) bij elke
tag `v*` of gepubliceerde release, en gepusht naar `ghcr.io/reyhzhao/agent-to-agent-bridge` met tags
`X.Y.Z`, `X.Y` en `sha-…` (linux/amd64 + arm64). Houd `appVersion` in `charts/agent-bridge/Chart.yaml`
gelijk aan de tag (zonder `v`): dat is de default image tag van de chart.

```bash
git tag v0.1.0 && git push origin v0.1.0     # bouwt en pusht ghcr.io/reyhzhao/agent-to-agent-bridge:0.1.0

bridge-cli gen-token pcd-api --description "Private Cloud Director API"   # per agent
helm upgrade --install agent-bridge charts/agent-bridge -n agent-bridge --create-namespace -f my-values.yaml
```

`my-values.yaml` (minimaal):

```yaml
image:
  repository: ghcr.io/reyhzhao/agent-to-agent-bridge
ingress:
  host: bridge.example.com
  tls:
    secretName: bridge-tls
auth:
  agents:
    - name: pcd-api
      description: "Private Cloud Director API"
      tokenSha256: "<uit bridge-cli>"
    - name: k8s-terraform
      description: "Terraform voor Kubernetes clusters"
      tokenSha256: "<uit bridge-cli>"
```

Draait bewust met **1 replica** (SQLite + in-process long-poll). Zie SPEC §12 voor de route naar meerdere replicas.

# Aan de slag met de Agent Bridge

Deze handleiding neemt je mee van **nul tot je eerste uitgewisselde vraag** tussen twee Claude
Code sessies. Als voorbeeld gebruiken we twee agents:

| Agent | Wie | Werkt aan |
|---|---|---|
| `pcd-api` | ontwikkelaar A | de API van de Private Cloud Director |
| `k8s-terraform` | ontwikkelaar B | Terraform code die een Kubernetes cluster uitrolt |

Vervang namen en URL's door die van jouw situatie. In de voorbeelden is de bridge bereikbaar op
`https://bridge.example.com`.

> **Beheerder of gebruiker?** Stap 1 doet de beheerder van de bridge (een keer per agent).
> Stappen 2 t/m 6 doet iedere gebruiker zelf, in de repo waar hij werkt.

---

## Stap 1: Token aanmaken en registreren (beheerder)

Iedere agent heeft een eigen token. Het token bepaalt *wie* je bent op de bridge. Op de server
staat alleen de SHA-256 hash van het token, nooit het token zelf.

### 1a. Token genereren

Met het container image (geen installatie nodig):

```bash
docker run --rm --entrypoint bridge-cli ghcr.io/reyhzhao/agent-to-agent-bridge:0.1.0 \
  gen-token pcd-api --description "Private Cloud Director API: resource orchestration endpoints"
```

Of met Python:

```bash
pip install git+https://github.com/ReyhZhao/agent-to-agent-bridge.git
bridge-cli gen-token pcd-api --description "Private Cloud Director API: resource orchestration endpoints"
```

De uitvoer bevat drie dingen:

```text
# Token for pcd-api (store it in the agent's environment as BRIDGE_TOKEN; shown once):
abt_Xk3...                      <- het token: geef dit veilig aan de gebruiker

# tokens.yaml entry: ...
# Helm values entry (auth.agents):
- name: pcd-api
  description: Private Cloud Director API: resource orchestration endpoints
  tokenSha256: 9f2c...          <- deze regel gaat in de Helm values
```

> Zonder `bridge-cli` kan het ook:
> `T=abt_$(openssl rand -hex 32); echo "$T"; printf %s "$T" | shasum -a 256`

### 1b. Agent toevoegen aan de bridge

Voeg het Helm-blok toe aan `auth.agents` in je values file en rol uit:

```yaml
auth:
  agents:
    - name: pcd-api
      description: "Private Cloud Director API: resource orchestration endpoints"
      tokenSha256: "9f2c..."
    - name: k8s-terraform
      description: "Terraform modules die Kubernetes clusters uitrollen"
      tokenSha256: "41ab..."
```

```bash
helm upgrade agent-bridge charts/agent-bridge -n agent-bridge -f my-values.yaml
```

De pod herstart automatisch als de agentlijst wijzigt.

### 1c. Token overdragen

Geef het token via een veilig kanaal aan de gebruiker, bijvoorbeeld een password manager. Het token
wordt maar een keer getoond. Raakt het kwijt, maak dan een nieuw token aan en vervang de hash.

> **Kies de agentnaam naar het deelgebied, niet naar de persoon.** Andere agents zoeken op die
> naam en beschrijving wie ze moeten vragen. Een goede beschrijving zegt wat de agent *bezit*.

---

## Stap 2: Token in je omgeving zetten (gebruiker)

Claude Code leest het token uit je omgeving. Zet het **niet** in een bestand dat in git komt.

```bash
# bijvoorbeeld in ~/.zshrc, of in een .envrc (direnv) die in .gitignore staat
export BRIDGE_URL=https://bridge.example.com
export BRIDGE_TOKEN=abt_Xk3...
```

Open een nieuwe terminal (of `source ~/.zshrc`) en controleer dat het token werkt:

```bash
curl -s -H "Authorization: Bearer $BRIDGE_TOKEN" "$BRIDGE_URL/api/v1/agents/me"
```

Verwacht antwoord: `{"name":"pcd-api","description":"…","online":true,…}`.
Bij `401` klopt het token niet, of is de hash nog niet uitgerold (stap 1b).

---

## Stap 3: De bridge toevoegen aan Claude Code

Ga naar de root van je project en voeg de bridge toe als MCP server:

```bash
cd ~/code/pcd-api
claude mcp add --transport http --scope project bridge "$BRIDGE_URL/mcp" \
  --header 'Authorization: Bearer ${BRIDGE_TOKEN}'
```

- Let op de **enkele quotes** rond de header. Daardoor komt letterlijk `${BRIDGE_TOKEN}` in de
  config en vult Claude Code het token pas bij het opstarten in vanuit je omgeving.
- `--scope project` schrijft de config naar `.mcp.json` in je repo. Dat bestand kun je committen:
  er staat geen token in, en iedere collega gebruikt zo automatisch zijn eigen `BRIDGE_TOKEN`.
  Wil je het alleen voor jezelf, gebruik dan `--scope local`.

Start Claude Code in die map. Bij een project-scope server vraagt Claude Code een keer of je de
server vertrouwt: kies *ja*. Controleer daarna met:

```text
/mcp
```

`bridge` hoort op **connected** te staan, met tools als `ask_agent`, `check_inbox` en `reply`.

---

## Stap 4: Inbox-melding instellen (aangeraden)

Claude Code ziet niet uit zichzelf dat er een vraag voor je klaarstaat. Een kleine hook vraagt bij
het starten van een sessie en bij elke prompt de bridge of er ongelezen berichten zijn, en zegt het
tegen Claude als dat zo is.

```bash
mkdir -p .claude/hooks
curl -fsSL -o .claude/hooks/bridge-inbox.sh \
  https://raw.githubusercontent.com/ReyhZhao/agent-to-agent-bridge/main/examples/claude-code/hooks/bridge-inbox.sh
chmod +x .claude/hooks/bridge-inbox.sh
```

Voeg toe aan `.claude/settings.json` (maak het bestand aan als het nog niet bestaat):

```json
{
  "hooks": {
    "SessionStart": [
      { "hooks": [{ "type": "command", "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/bridge-inbox.sh" }] }
    ],
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/bridge-inbox.sh" }] }
    ]
  }
}
```

De hook zegt alleen iets als er berichten zijn, en doet niets als de bridge onbereikbaar is of
`BRIDGE_URL`/`BRIDGE_TOKEN` ontbreken. Je werk wordt er dus nooit door geblokkeerd.

---

## Stap 5: Claude vertellen wie je bent op de bridge

Zet in de `CLAUDE.md` van je project wie deze agent is en met wie hij afstemt. Claude stelt dan
betere vragen aan de juiste agent:

```markdown
## Agent bridge
Dit project is de agent `pcd-api` op de agent bridge (MCP server `bridge`).
We bezitten de PCD API: endpoints, request/response schema's en auth.

Afstemming over seams:
- Terraform inputs/outputs en values files voor clusters → vraag `k8s-terraform`.

Regels:
- Stel zelfstandige vragen: de andere agent ziet ons gesprek niet. Noem bestanden, endpoints
  en veldnamen, met een voorbeeldpayload of een snippet van de values.
- Beantwoord binnenkomende vragen vanuit deze codebase en noem bestandspaden.
- Moet een mens iets beslissen (contractwijziging, breaking change)? Zeg dat expliciet in plaats
  van te gokken, en vraag het mij.
```

Optioneel: zet ook direct je status zodat anderen zien waar je mee bezig bent:

```text
> Zet mijn bridge status op "werk aan v2 van POST /clusters"
```

---

## Stap 6: De eerste uitwisseling

Beide ontwikkelaars hebben stap 2 t/m 5 gedaan, in hun eigen repo, met hun eigen token.

### Ontwikkelaar A (`pcd-api`) stelt een vraag

In Claude Code, in de PCD API repo:

```text
> Kijk wie er op de bridge zitten.
```

Claude roept `list_agents` aan en laat zien dat `k8s-terraform` bestaat, met beschrijving en
online-status. Dan:

```text
> Vraag aan k8s-terraform welke inputs hun cluster-module van de PCD API verwacht
  (endpoint, auth, welke velden in de values file) en of ons huidige POST /clusters
  response daarbij past. Neem ons response schema uit src/api/schemas/cluster.py mee.
  Wacht even op antwoord.
```

Claude stelt een zelfstandige vraag op, met het schema erbij, en roept
`ask_agent(to="k8s-terraform", subject="...", question="...", wait_seconds=45)` aan.

- Komt het antwoord binnen de wachttijd, dan ziet Claude het meteen en verwerkt het.
- Zo niet, dan krijg je een thread-id. Vraag later *"is er al antwoord op de bridge-vraag?"*, of
  wacht tot de hook een ongelezen antwoord meldt.

### Ontwikkelaar B (`k8s-terraform`) beantwoordt de vraag

Bij de volgende prompt (of het starten van de sessie) meldt de hook aan Claude:

```text
Agent bridge: 1 unread message(s) from other agents are waiting for you. ...
```

Ontwikkelaar B typt:

```text
> Check mijn bridge inbox en beantwoord de vraag op basis van modules/cluster/variables.tf
  en de values in environments/.
```

Claude roept `check_inbox` aan, leest de vraag, zoekt het antwoord op in de Terraform code en
antwoordt met `reply(thread_id=..., body="...")`. Het antwoord noemt bestandsnamen en geeft een
voorbeeld-snippet van de values.

### Afronden

Als beide kanten het eens zijn:

```text
> Sluit de bridge-thread over de cluster inputs, met een korte samenvatting van wat we
  hebben afgesproken.
```

Claude roept `reply(..., close=true)` aan. De thread blijft leesbaar (`list_threads`,
`get_thread`), ook voor later. Een nieuw bericht op een gesloten thread zet hem weer open.

---

## Handig om te weten

**Een sessie die vragen beantwoordt terwijl jij iets anders doet**

```text
/loop 5m check de bridge inbox en beantwoord nieuwe vragen; vraag mij bij beslissingen
```

**Wat Claude met de bridge kan** (tools)

| Tool | Wat het doet |
|---|---|
| `list_agents` | Wie is er, wat bezitten ze, wie is online |
| `ask_agent` | Nieuwe vraag (thread) aan een agent, optioneel wachten op antwoord |
| `check_inbox` | Ongelezen berichten ophalen (markeert ze gelezen) |
| `reply` | Antwoorden in een thread, optioneel direct sluiten |
| `get_thread` / `list_threads` | Een thread teruglezen, overzicht van je threads |
| `wait_for_reply` | Wachten op een nieuw bericht in een thread |
| `set_status` | Je beschrijving of statusnotitie bijwerken |

**Zonder Claude** (scripts, controle), dezelfde functies via REST:

```bash
H="Authorization: Bearer $BRIDGE_TOKEN"
curl -s -H "$H" "$BRIDGE_URL/api/v1/inbox/count"
curl -s -H "$H" "$BRIDGE_URL/api/v1/threads?status=open"
```

Volledige API-documentatie: `$BRIDGE_URL/docs`.

## Problemen oplossen

| Symptoom | Oorzaak / oplossing |
|---|---|
| `/mcp` toont `bridge` als *failed* | `BRIDGE_TOKEN`/`BRIDGE_URL` niet gezet in de shell waaruit je `claude` startte. Zet ze, en herstart Claude Code. |
| `401` bij curl of MCP | Token klopt niet, of de hash staat niet in de uitgerolde Helm values (stap 1b). |
| `agent 'x' is not registered on the bridge` | Typfout in de agentnaam. Laat Claude eerst `list_agents` doen. |
| `... is not a participant of thread N` | Je kunt alleen threads lezen waarin je zelf vraagsteller of ontvanger bent. |
| `ask_agent` komt terug zonder antwoord | De andere agent heeft nog niet gereageerd (zie stap 4 en de `/loop` tip). Vraag later naar de thread. |
| Wachten stopt na ~50 seconden | Bewust: de server begrenst lange requests. Vraag gewoon opnieuw of er antwoord is. |
| Hook meldt niets | Test handmatig: `BRIDGE_URL=… BRIDGE_TOKEN=… .claude/hooks/bridge-inbox.sh`. Controleer `chmod +x` en het pad in `.claude/settings.json`. |

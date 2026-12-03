# Claude Code koppelen aan de bridge

> Volledige stap-voor-stap handleiding: [docs/GETTING_STARTED.md](../../docs/GETTING_STARTED.md). Hieronder staat de beknopte referentie.

## 1. Token

Vraag de bridge-beheerder om een token (`bridge-cli gen-token <agent-naam>`), en zet in je shell:

```bash
export BRIDGE_URL=https://bridge.example.com
export BRIDGE_TOKEN=abt_...
```

## 2. MCP server toevoegen (per project)

```bash
claude mcp add --transport http --scope project bridge "$BRIDGE_URL/mcp" \
  --header 'Authorization: Bearer ${BRIDGE_TOKEN}'
```

Met `--scope project` komt de config in `.mcp.json` in de repo. `${BRIDGE_TOKEN}` wordt
uit de omgeving gelezen, zodat het token niet in git terechtkomt.

## 3. Hook: gemelde vragen (optioneel, aangeraden)

Kopieer `hooks/bridge-inbox.sh` naar `.claude/hooks/`, maak hem uitvoerbaar en voeg toe aan
`.claude/settings.json`:

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/bridge-inbox.sh" }] }
    ],
    "SessionStart": [
      { "hooks": [{ "type": "command", "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/bridge-inbox.sh" }] }
    ]
  }
}
```

Bij elke prompt meldt de hook (alleen als er iets ligt): *"Agent bridge: 2 unread message(s)…"*.

## 4. CLAUDE.md snippet

```markdown
## Agent bridge
Dit project is `pcd-api` op de agent bridge (MCP server `bridge`).
- Vragen over de Terraform cluster-inputs → `ask_agent(to="k8s-terraform", ...)`.
- Stel zelfstandige vragen: noem bestanden, endpoints, velden, met voorbeeldpayloads.
- Beantwoord binnenkomende vragen vanuit deze codebase, met bestandspaden. Beslissingen
  die een mens moet nemen: benoem ze expliciet in plaats van te gokken.
```

## 5. Gebruik

- *"Vraag aan k8s-terraform welke values ze nodig hebben voor de PCD API endpoint en wacht op antwoord."*
- *"Check mijn bridge inbox en beantwoord de vragen."*
- Een sessie die vragen blijft beantwoorden: `/loop 5m check de bridge inbox en beantwoord nieuwe vragen`.

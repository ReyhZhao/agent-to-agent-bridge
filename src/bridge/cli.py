"""bridge-cli: token helpers.

  bridge-cli gen-token <agent-name> [--description TEXT]
      Prints a new random token (give it to the agent owner) and the tokens.yaml / Helm
      values entry containing only its SHA-256 hash.

  bridge-cli hash-token <token>
      Prints the SHA-256 hash of an existing token.
"""

import argparse
import secrets

import yaml

from bridge.auth import hash_token


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="bridge-cli", description="Agent bridge token helpers")
    sub = parser.add_subparsers(dest="cmd", required=True)

    gen = sub.add_parser("gen-token", help="generate a token for an agent")
    gen.add_argument("name")
    gen.add_argument("--description", default="")

    hsh = sub.add_parser("hash-token", help="print the SHA-256 hash of a token")
    hsh.add_argument("token")

    args = parser.parse_args(argv)
    if args.cmd == "gen-token":
        token = "abt_" + secrets.token_urlsafe(32)
        entry = {"name": args.name, "description": args.description, "token_sha256": hash_token(token)}
        print(f"# Token for {args.name} (store it in the agent's environment as BRIDGE_TOKEN; shown once):")
        print(token)
        print("\n# tokens.yaml entry:")
        print(yaml.safe_dump({"agents": [entry]}, sort_keys=False).rstrip())
        print("\n# Helm values entry (auth.agents):")
        helm = {"name": args.name, "description": args.description, "tokenSha256": entry["token_sha256"]}
        print(yaml.safe_dump([helm], sort_keys=False).rstrip())
    else:
        print(hash_token(args.token))


if __name__ == "__main__":
    main()

# mcprack-sync-hermes

Set up [Hermes Agent](https://github.com/NousResearch/hermes-agent) (Nous
Research) from a [mcprack](https://github.com/VitexSoftware/mcprack) catalog in
one step:

- the MCP servers you selected in mcprack → `mcp_servers` in `~/.hermes/config.yaml`
- the LLM mcprack recommends → `providers.mcprack` and, on a fresh install, the
  `model` block
- the secrets both refer to → `~/.hermes/.env`

`$HERMES_HOME` is honoured, as Hermes does (profiles, containers).

## Screenshots

Taken against a local demo server.

![Synchronizing servers and the LLM into Hermes Agent](screenshots/sync.png)

![Dry run showing what would change](screenshots/dry-run.png)

![The resulting Hermes configuration](screenshots/config.png)

## Install and set up

Hermes Agent itself is installed separately, see its documentation.

```bash
sudo apt install mcprack-sync-hermes
# a personal API token from mcprack (Account → API tokens) with the scopes
# config:read, proxy:access and llm:access
mcprack-sync-hermes configure --url https://mcprack.example.com   # asks for the token
mcprack-sync-hermes sync --set-default
hermes mcp list
```

`proxy:access` is needed because Hermes reaches the MCP servers through
mcprack's relay with this token. The "Client sync tool" preset does not include
it; use "Client sync tool on an OAuth instance" or pick the scopes by hand.

Settings live in `~/.config/mcprack/client.env` (shared with the other
`mcprack-sync-*` tools). On a trusted private network with plain `http://` use
`configure --allow-insecure`.

## Sync

```bash
mcprack-sync-hermes sync                 # servers + LLM
mcprack-sync-hermes sync --set-default   # also make the mcprack LLM Hermes' default
mcprack-sync-hermes sync --no-llm        # servers only
mcprack-sync-hermes sync --dry-run
mcprack-sync-hermes status
```

In a running Hermes session use `/reload mcp` after a sync.

- Only the `mcp_servers` entries mcprack manages are touched; your own servers
  stay. On a managed entry, what *you* set - `enabled`, `timeout`,
  `connect_timeout`, `tools`, `ssl_verify`, `client_cert`,
  `supports_parallel_tool_calls`, `auth` - is kept.
- Comments and key order in `config.yaml` are preserved.
- The mcprack LLM becomes Hermes' default only with `--set-default`, or when
  Hermes has no default model yet. Other providers stay as they are.
- Trust on first use: once Hermes has an address for the `mcprack` provider, a
  plain (timer) sync never switches it to a different one - it warns instead.
  Run `sync --set-default` to accept the new address.

## Security

- `config.yaml` holds no secrets, only `${MCPRACK_TOKEN}` and
  `${MCPRACK_LLM_KEY}`. Both values are in `.env`, written with mode `0600`.
  The same applies to the `.bak` copy made before each change.
- The token is stored only when a server on mcprack's own origin asks for it,
  and the LLM key is only obtained for a gateway on that origin.
- Everything mcprack sends is validated first (`mcprack-client`): no
  `command`/`args`/`env`, same origin as `MCPRACK_URL`, no other `${…}`
  references; otherwise nothing is written.

## Agent Skills

`sync` also writes the skills you selected in mcprack into `$HERMES_HOME/skills` (`~/.hermes/skills`).
A skill directory you made yourself is never overwritten or removed; only the
skills mcprack put there are. Skip skills with `sync --no-skills`.

Scripts inside skills are programs your agent may run, so they are synced only
after `mcprack-sync-hermes configure --allow-skill-scripts` on that machine.

## Server groups

Only the mcprack server groups you choose are registered, one entry
`mcprack-<group>` per group (create groups at `<mcprack>/groups`).

```bash
mcprack-sync-hermes sync                 # asks which groups, then for confirmation
mcprack-sync-hermes sync --group NAME    # no questions; repeatable
```

The choice is remembered. Unattended runs use it and never add a group by
themselves; without a confirmed choice they change nothing. After a sync in a
terminal you are offered the hourly systemd user timer.

## Automatic updates

```bash
systemctl --user enable --now mcprack-sync-hermes.timer
```

## Windows

In PowerShell:

```powershell
winget install --id astral-sh.uv -e
```

Then in a new PowerShell window, where `uv` is on `PATH`:

```powershell
uv tool install mcprack-sync-hermes
uvx mcprack-sync-hermes configure --url https://mcprack.example.com
uvx mcprack-sync-hermes sync --set-default
```

`configure` asks for your personal API token; do not put it on the command line.
A `sync` in a terminal offers an hourly scheduled task. To remove it:

```powershell
schtasks /Delete /TN mcprack-sync-hermes /F
```

- Synced configuration: `%LOCALAPPDATA%\hermes\` (or `%HERMES_HOME%`)
- Tool settings, including the token: `%USERPROFILE%\.config\mcprack\client.env`

These files are protected by the permissions of your user profile; there are no
Unix file modes on Windows.

## License

MIT

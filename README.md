# Open WebUI connection kit for API429

[Краткая инструкция на русском](README.ru.md)

Run a separate, single-user Open WebUI instance on your laptop or diagnose an existing environment file without connecting to a provider. The Python utility uses only the standard library. You can try it before installing Docker.

```sh
python3 kit.py check-env examples/valid.env.sample
python3 kit.py check-env examples/legacy.env.sample
```

The second example exits with code 1. It demonstrates an SDK alias that Open WebUI ignores and a placeholder key. Both fixtures contain synthetic values.

## Start a new local instance

Use macOS or Linux, Python 3.11+, and a current Docker Engine with Compose v2 or newer. Work from a fresh checkout on a trusted, single-user computer. Confirm that your Docker context points to the **local** daemon, port 3210 is free and there is no project or volume belonging to another installation named `api429-local-chat`. Unset `COMPOSE_PROJECT_NAME` if set. For existing installations use the diagnostic command below instead.

```sh
docker context show
docker compose ls -a
docker volume ls --filter name=api429-local-chat
python3 kit.py setup
python3 kit.py check
docker compose --env-file /dev/null -f compose.yaml config --quiet
docker compose --env-file /dev/null -f compose.yaml up -d
```

1. At the hidden prompt, paste one API429 key without quotes or a Bearer prefix. Setup refuses to overwrite an existing file.
2. Once started, open [127.0.0.1:3210](http://127.0.0.1:3210) and immediately register the first account. The first user becomes administrator. Subsequent public signups are disabled. Keep the service on loopback and avoid forwarding this port.
3. Select a text model from the current list. An optional first prompt is “Write one sentence about the Moon.” A live request sends content to the provider and may incur charges. Starting the stack can download components and contact the provider. Only the Python checks are offline.

Stop the stack with `docker compose --env-file /dev/null -f compose.yaml down`. The named volume retains chat history, credentials and the session secret. The local key file also remains. Keep both private. To rotate a key, stop the stack, revoke the old key, remove only your old `.local/api429_key`, then repeat setup and start.

### How the key is handled

Setup stores plaintext in an ignored file with mode 600 under a private directory. Compose mounts it as a [file secret](https://docs.docker.com/compose/how-tos/use-secrets/). The startup shell reads it into the backend process environment. The key stays out of the Compose manifest and command arguments. Anyone with Docker, host administrator or sufficient container access may still read it. Never share backend logs, environment dumps, data volumes or real configuration files.

## Diagnose an existing deployment

```sh
python3 kit.py check-env /path/to/private.env
python3 kit.py check-env - < /path/to/private.env
```

Use a local file containing **literal** `NAME=value` lines up to 64 KiB in UTF-8. A single pair of surrounding quotes and full-line comments are accepted. No interpolation, shell evaluation, inline comments or multiline syntax. The checker ignores unrelated variables and prints fixed messages only. It does not read running containers, the host environment or the WebUI database.

| Finding | What to check |
| --- | --- |
| E_ALIAS, E_URL | Set `OPENAI_API_BASE_URLS=https://gateway.api429.com/v1`. Remove method paths and duplicated `/v1`. |
| E_SHADOW | Nonempty plural settings take precedence over `OPENAI_API_BASE_URL` and `OPENAI_API_KEY`. Use one form consistently. |
| E_PAIRS, E_EMPTY_URL, E_MULTIPLE | Inspect semicolon-separated URLs and keys. This profile handles a single connection. A multi-provider setup needs a separate review. |
| E_KEY | Check key formatting. Only a live request can establish whether a credential works. |
| W_SAVED | Check **Admin Panel → Settings → Connections** for previously saved settings. This example disables persistent configuration, so UI changes can reset on restart. |

Exit 0 indicates local checks passed, possibly with a warning. Exit 1 means configuration problems. Exit 2 means usage, I/O or encoding failure. `check` verifies only the local secret and permissions. `check-env` checks a standalone settings file, which must include its own key setting.

## Verification and references

Run `python3 -m unittest discover -s tests -v`. With Docker Compose installed, tests render the configuration and syntax-check the startup shell without launching containers. No live inference is required. Review upstream changes before changing the pinned image version.

- [API429 connection guide](https://api429.com/en/integrations/open-webui)
- [Open WebUI environment reference](https://docs.openwebui.com/reference/env-configuration/)
- Open WebUI v0.14.3 [provider settings](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/config.py#L310-L338), [first user registration](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/open_webui/routers/auths.py#L995-L1000) and [startup script](https://github.com/open-webui/open-webui/blob/v0.14.3/backend/start.sh)

[MIT](LICENSE) covers this kit. The upstream Open WebUI image is separately licensed.

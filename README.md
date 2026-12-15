# pt-cli

pt-cli is the C3G database [client](https://github.com/c3g/project_tracking_cli). It communicates with [project tracking](https://github.com/c3g/project_tracking), the C3G database API.

Python 3.11 or newer is required. The default development version is 3.14 (`.python-version`); CI tests 3.11 to 3.14.

To install:

```bash
git clone https://github.com/c3g/project_tracking_cli
cd project_tracking_cli/
python -m venv venv
source venv/bin/activate
pip install .
pt-cli -h
```


To query the dev API at project-tracking.c3g-app.dev-sd4h.ca:

```bash
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca help
```

To access a route from the `help` command list, for example `/project`, run this command:
```bash 
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca route /project
```

The `route` command selects the HTTP method:
- `POST`, when you give `--data` or `--data-file`
- `GET`, in all other cases

If an endpoint needs a specific HTTP verb, you can set it with `--method`.

```bash
# Force POST even without a payload
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca route /admin/create_project/cphi-test --method POST

# Explicit GET
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca route /project --method GET
```

A listing longer than 50000 rows (e.g. `route /project/MOH-Q/files`) is sent by the API in pages. `route` gets
the pages one after the other and prints them as one reply, `{"DB_ACTION_OUTPUT": [...], "next_after_id": null}`,
so `jq '.DB_ACTION_OUTPUT[]'` works as before; it keeps one page in memory at a time. If a page fails, pt-cli exits
with an error and leaves unfinished JSON. To page by hand, put `limit` (and `after_id`) in the json yourself:
`route '/project/MOH-Q/files?json={"limit": 1000}'` prints that one page with its `next_after_id`.

To create a project with optional JSON metadata, use the dedicated command:

```bash
# Create/fetch project by name only
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca admin create-project --name cphi-test

# Create/fetch project with external metadata sent as JSON body
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca admin create-project --name cphi-test --ext-id 123 --ext-src lims
```

Equivalent raw route form:

```bash
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --data '{"ext_id":123,"ext_src":"lims"}' route /admin/create_project/cphi-test --method POST
```

Commands working on one project need it: give `--project`, or set `project:` in `./connect.yaml` or
`~/.config/pt_cli/connect.yaml`. There is no default project. `ingest` commands without one use the
`project_name` of the JSON. Project names are matched ignoring case, so `--project my-project` finds `MY-PROJECT`.

```bash
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT ingest run_processing --input-json run_processing.json
```

To list the values the server accepts for controlled fields, run this command. It shows the enum values
(e.g. `readset_state`, `readset_lane`) and the analysis operations accepted by `ingest analysis`
(`operation_name`, `operation_pipeline`, `operation_protocol`):

```bash
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca vocabulary
```


To write one [nf-core/oncoanalyser samplesheet](https://nf-co.re/oncoanalyser/latest/docs/usage/#samplesheet)
per sample group, `<group>.samplesheet.csv`, for every group of the given specimens or the named groups,
DNA and RNA together unless you give `--nucleic_acid_type`:

```bash
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT digest oncoanalyser_samplesheet --specimen_name SPECIMEN-1 --endpoint abacus -o samplesheets/
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT digest oncoanalyser_samplesheet --sample_group_name SPECIMEN-1_G1 --endpoint abacus
```

To list and edit the groups of samples analysed together (declared with `sample_group_name` at ingestion):

```bash
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT sample_group list --specimen_name SPECIMEN-1
# The groups a sample belongs to
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT sample_group list --sample_name SAMPLE-1-1RT
# Add samples (creates the group when it doesn't exist) and/or remove samples; a group left empty is deleted
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT sample_group edit --name SPECIMEN-1_G1 --add SAMPLE-1-1RT
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT sample_group edit --name SPECIMEN-1_G1 --remove SAMPLE-1-1DN
# Rename a group (its id is in 'sample_group list'); deprecate, delete and curate work the same way
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca --project MY-PROJECT --data '{"modification": [{"table": "sample_group", "id": [1], "column": "name", "new": "SPECIMEN-1_G3"}]}' edit
```

## Log in

The API checks COmanage tokens itself (`AUTH_MODE` `oidc` on the server), with `c3g-oidc`, installed with pt-cli.
Without `--url-root`, pt-cli uses the production API, `https://project-tracking.c3g-app.sd4h.ca`. Log in once per API:

```bash
pt-cli --url-root https://project-tracking.c3g-app.dev-sd4h.ca login
# To log in, open https://... and enter code: ABCD-1234
```

Open the URL in any browser, enter the code and log in with your institution. pt-cli keeps the token in
`~/.config/pt_cli/tokens/<API host>.json` (`<scheme>_<API host>.json` for an address that isn't https; only you can read it; `token_file` in `connect.yaml` changes it) and
refreshes it by itself. In a terminal, any command logs you in when needed. Scripts and cron jobs never do: run
`pt-cli login` in a terminal first.

```bash
pt-cli logout   # forget the token of this API
pt-cli token    # print the access token, e.g. for Authorize in the API's /docs
```

After you join or leave a COmanage group, run `pt-cli login` again: a refreshed token keeps the groups you had
when you logged in. Owning a group counts as being in it.

What you can do depends on your COmanage groups, per database: read, ingest (and read), modify (edit, delete,
deprecate, curate, sample groups; and the rest). Admins can do everything, including `admin create-project`.

### Robots (cron jobs, Jenkins)

**For now, a person logs in for the job.** CILogon doesn't allow client credentials yet. Run `pt-cli login` once, as
the job's account, in a terminal. pt-cli then refreshes the token without a terminal until the refresh token expires
(30 days on the test registry), and several commands at once share it. When it expires, the job's commands exit with
code 3: alert on it, and log in again. The job has your rights, and the API's log shows your name for its requests.

### Busy database

The API runs writes to a database one at a time. When another write to the same database runs too long, the API
refuses yours (nothing is done) and says when to try again. pt-cli then waits and sends it again by itself, for 10
minutes at most:

```
WARNING:Database busy with another write: retrying in 30 s (attempt 2)
```

`--retry-for SECONDS` (or `retry_for:` in `connect.yaml`) changes the 10 minutes; `0` never retries. Reads are never
refused this way.

### Exit codes

| Code | Meaning | What to do |
|---|---|---|
| 0 | Success, maybe with warnings | |
| 1 | The API refused the request: bad data, unknown project (`BadRequestError (HTTP 400)`), duplicate (`ConflictError (HTTP 409)`) | Read the error and fix the request |
| 2 | Unknown command or option | See `pt-cli <command> --help` |
| 3 | Not logged in, or the login expired and can't be refreshed | `pt-cli login` in a terminal |
| 4 | Logged in, but your groups don't give the role this needs on the project's database | Ask for the group in COmanage |
| 5 | A write's database stayed busy with other writes for longer than `--retry-for`: nothing was done | Run it again later |
| 6 | No API answers at `--url-root`, the path isn't one of its routes, or the route takes another method | Use the API's address alone, e.g. `https://project-tracking.c3g-app.sd4h.ca`; for `route`, give `--method` |
| 7 | The API or its database failed (`ServerError (HTTP 500)`), not the request | Report the error with its reference and your payload; check what was saved before sending it again |

## Test the client on a local server (developer mode)
Install pt-cli in dev mode, with pip's `-e` option. This mode applies your source code changes to the installation automatically.
```bash
git clone https://github.com/c3g/project_tracking_cli
cd project_tracking_cli/
python -m venv venv
source venv/bin/activate
pip install -e .
pt-cli -h
```

After you start a [project_tracking server on your local machine](https://github.com/c3g/project_tracking#from-github-with-sqlite-best-for-developer), you can test the client and add new features.

```bash
# Printing all routes
pt-cli --url-root http://127.0.0.1:5000 help
# Creating a project named my-project
pt-cli --url-root http://127.0.0.1:5000 route /admin/create_project/my-project --method POST
# Creating a project with metadata
pt-cli --url-root http://127.0.0.1:5000 admin create-project --name my-project --ext-id 1 --ext-src lims
# Should return
# {"creation": "2023-04-13T13:50:39.781030", "id": 1, "name": "MY-PROJECT", "tablename": "project"}
# Checking what projects are available
pt-cli --url-root http://127.0.0.1:5000  route project
# Should return
# {"Projetc list": ["MY-PROJECT"]}
```

## Tab completion

```bash
# Generating completion file for bash
pt-cli -s bash > _pt-cli
# Generating completion file for zsh
pt-cli -s zsh > _pt-cli
# For oh-my-zsh users
pt-cli -s zsh > ~/.oh-my-zsh/completions/_pt-cli
```
After you generate the file, run `source` on it to enable tab completion. If you use oh-my-zsh, reload your environment instead.
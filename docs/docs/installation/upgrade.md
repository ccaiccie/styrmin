---
title: Upgrade Styrmin
sidebar_label: Upgrade
sidebar_position: 5
description: Upgrade a Styrmin install with helm upgrade. The server applies the database changes of the new release when it starts.
---

## Upgrade Styrmin

To upgrade Styrmin, run `helm upgrade` with the chart of the new release.
When the new server starts, it applies the database changes of the release
before it serves requests. You run no other command.

A database that was created before v0.1.48 and has no recorded revision
needs a manual step first: see
[Database created before v0.1.48](#database-created-before-v0148).

### Run the upgrade

```shell
helm upgrade styrmin \
  oci://registry.opsmill.io/opsmill/chart/styrmin \
  --version "$STYRMIN_VERSION" \
  -n styrmin \
  -f my-values.yaml \
  --wait --timeout 15m
```

- `$STYRMIN_VERSION` is the release you upgrade to. The chart and the
  container image have the same version number.
- `my-values.yaml` is the values file you installed with. Pass it with `-f`
  rather than `--reuse-values`. With `--reuse-values`, Helm keeps the values
  of the release you installed instead of the default values of the new
  chart (see `--reset-then-reuse-values` in `helm upgrade --help`), so the
  server can miss defaults that the new chart adds, such as the
  [startup probe](#startup-probe-and-helm-timeout).
- `--timeout 15m` is longer than the 600 seconds that the startup probe
  gives the server to start. See
  [Startup probe and Helm timeout](#startup-probe-and-helm-timeout).

### What the server does with the database at start

The database records the revision of its schema. Each database change of a
release is a revision. When it starts, the server reads the recorded
revision and acts on it:

| Your database | Automatic migration on (default) | Automatic migration off |
|---------------|----------------------------------|-------------------------|
| Empty, as on a new install | Builds the schema by applying every revision, then starts | Refuses to start and changes nothing |
| At an older revision | Applies the pending revisions, then starts | Refuses to start and changes nothing |
| At the latest revision | Applies nothing and starts | Applies nothing and starts |
| At a revision that this release does not know, after a `helm rollback` | Applies nothing, logs a warning and starts | Applies nothing, logs a warning and starts |
| Tables and no recorded revision, built by a Styrmin server of v0.1.48 to v0.2.6 | Records revision `859c9d31dc11`, the latest revision of v0.1.50 to v0.2.6, applies the revisions after it, then starts | Refuses to start and changes nothing |
| Tables and no recorded revision, created before v0.1.48 | Refuses to start and changes nothing | Refuses to start and changes nothing |

Servers of v0.2.6 and earlier created the missing tables when they started,
and recorded no revision unless someone ran `styrmin db migrate`. The server
tells a database created on v0.1.48 or later from an older one by the index
`ix_backup_instance_id` on `backup.instance_id`, which v0.1.48 added.

The server applies all the pending revisions of one start in one
transaction. If one of them fails, nothing is applied and the database stays
at the revision it had before.

#### What you see in the server log

On a database that a server of v0.1.48 to v0.2.6 built, the first upgrade
logs these lines, with one `Applied database revision` line for each
revision it applies:

```text
The database has no recorded revision and has the index ix_backup_instance_id of v0.1.48: recording revision 859c9d31dc11 (v0.2.6)
Applied database revision <revision>
The database is at revision <revision>
```

On a database at an older revision, the first line is
`The database is at revision <revision>`, with the revision before the
upgrade.

On a database that is already at the latest revision, the line is:

```text
The database is at revision <revision>, the latest: nothing to apply
```

The chart starts the server with `styrmin server start`. This command
applies the revisions before the web server starts, then the application
start checks the database again. So after an upgrade, the log has both the
lines of the upgrade and a line that says there is nothing to apply.

No log line contains the database URL or the database password.

On a new install, the server container can restart once or twice before it
is ready, while PostgreSQL and the Prefect server start. Earlier releases do
the same.

### When a database change fails

When a revision fails, the server exits with a non-zero code (1 with the
chart's default command), and the log names the revision and the error.
The database stays at the revision it had before this start. Kubernetes
then restarts the server container, which tries again.

The chart keeps the default rolling update of the server Deployment. With
one replica, the pod of the previous release keeps serving requests until
the new pod is ready, so a failed database change does not stop Styrmin.

### Several server processes

On PostgreSQL, several server processes can start at the same time, for
example several replicas, or `--workers` in the server's `args`. The
processes take a PostgreSQL lock one after the other, so one process applies
the revisions. The others log
`another server process is applying database revisions; waiting`, then find
nothing to apply and start.

Once a process holds that lock, each revision waits at most 10 seconds for a
lock on a table. A transaction of the previous release's pod can hold such a
lock. After 10 seconds, the revision fails, every revision of this start is
rolled back, and Kubernetes restarts the server container, which tries
again. The previous release's pod keeps serving requests.

SQLite has no lock between processes. On SQLite, run one server process.

### Startup probe and Helm timeout

The server answers `/health` only after it has applied the revisions. The
chart therefore gives the server container a startup probe: it checks
`/health` every 10 seconds, up to 60 times, so the server has 600 seconds to
start. Kubernetes runs the liveness and readiness probes only after the
startup probe succeeds.

To change the budget, set the `startupProbe` value:

```yaml
startupProbe:
  httpGet:
    path: /health
    port: http
  periodSeconds: 10
  timeoutSeconds: 5
  failureThreshold: 120   # 1,200 seconds
```

To remove the startup probe, set `startupProbe: null` in your values file,
or pass `--set startupProbe=null`. An empty map, `startupProbe: {}`, does
not remove it: Helm merges an empty map with the chart's default probe.

When you run `helm upgrade` with `--wait`, or with `--atomic` (Helm 3) or
`--rollback-on-failure` (Helm 4), give `--timeout` a value longer than the
startup probe's budget, for example `--timeout 15m`. Helm's default timeout
is 5 minutes. A shorter timeout can make Helm report a failed upgrade, or
roll it back, while the server is still applying the revisions.

### Turn the automatic migration off

Turn the automatic migration off when the server's database user cannot
create or alter tables, or when you apply the database changes with a
separate job. Set this value:

```yaml
styrmin:
  database:
    migrateOnStart: false
```

The chart passes it to the server as `STYRMIN_DB_MIGRATE_ON_START`. When it
is off, the server applies nothing but still reads the recorded revision. It
starts only when the database is at the latest revision, or at a revision
that this release does not know. Otherwise it exits and changes nothing. Its
message tells you to run `styrmin db migrate`, except for a database created
before v0.1.48, which the last section of this page covers.

`styrmin db migrate` applies the pending revisions whatever the setting says,
and handles every database state the way the server start does. Run it with
the image of the release you upgrade to, with the same `STYRMIN_DB_*`
settings as the server. The chart does not run this command for you.

### Roll back with `helm rollback`

`helm rollback` to v0.2.6, from the first release that applies the
revisions at start, needs no database step. The v0.2.6 server does not read
the recorded revision. It creates only the tables that are missing, then
serves on the newer schema. This works because a Styrmin revision only adds
tables, columns, indexes or constraints, and drops or renames one only a
release after the code stopped using it. A later `helm upgrade` finds the
database at the latest revision and applies nothing.

Between two releases that both apply the revisions at start, the older
server finds a recorded revision that it does not know. It applies nothing,
logs a warning that names the revision, and starts. A rollback of one
release is supported. To go back more than one release, the revisions must
be undone by hand with `styrmin db downgrade`, run with the image of the
newer release.

### Database created before v0.1.48

The server refuses a database that has Styrmin tables, no recorded revision,
and no index `ix_backup_instance_id` on `backup.instance_id`. Revision
`9548830f81cd` added this index in v0.1.48. Servers of v0.2.6 and earlier
created missing tables at start, but did not add columns or indexes to
existing tables. So a database created before v0.1.48 has the tables of
later releases, but not all of their columns and indexes.

The server changes nothing in such a database. It exits and logs:

```text
The database has no recorded revision and was created before Styrmin v0.1.48. Nothing was changed. Either reinstall Styrmin with an empty database, or bring the schema to revision 859c9d31dc11 by hand and run `styrmin db stamp 859c9d31dc11`. See https://docs.styrmin.app/docs/installation/upgrade#database-created-before-v0148
```

You have two ways forward:

- Reinstall Styrmin with an empty database. The server builds the schema
  from the revisions when it starts. The records of the old database are not
  carried over.
- Bring the schema to revision `859c9d31dc11` by hand. This is the schema
  that Styrmin v0.2.6 builds on an empty database. Add the columns, indexes
  and constraints that your database lacks, then record the revision:

  ```shell
  styrmin db stamp 859c9d31dc11
  ```

  Run the command with the image of the release you upgrade to, with the
  same `STYRMIN_DB_*` settings as the server. `styrmin db stamp` records the
  revision and does not change the schema. At its next start, the server
  applies the revisions after `859c9d31dc11`.

### Related pages

- [Install Styrmin on a local vCluster](./vcluster-local.md) and
  [Install Styrmin on DigitalOcean](./digitalocean.md): the install
  commands and values files.
- [Configuration](../reference/configuration.md): the
  `STYRMIN_DB_MIGRATE_ON_START` setting.
- [Beta status](../beta-status.md): the changes to make before you upgrade
  from the alpha.

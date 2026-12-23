# Shared by api/docker-entrypoint.sh and worker/docker-entrypoint.sh
# (`source`d, not executed directly). Codex finding #24 (PR #6): an
# EXISTING `documents_data` volume created by an older image generation
# (one that ran `USER 10001` from the first `docker run`, before the
# image pre-created `/data/documents` owned by `appuser` -- see this
# Dockerfile's own comment on that) can be root:root-owned. Mounting
# that volume under a newer, non-root-by-default image then breaks
# startup outright: "permission denied" writing to /data/documents.
#
# Both Dockerfile stages now default to running as root (no `USER
# 10001` before `ENTRYPOINT`) specifically so this function can run as
# root once per container start, fix the mount's ownership if needed,
# and then drop to the real, non-root `appuser` (uid/gid 10001) before
# any application code ever runs -- docs/DECISIONS.md P7-003 ("every
# production image runs as non-root") still holds for the actual
# long-running process; only this brief, root-only fixup step runs as
# root, and only when it finds work to do.
#
# Idempotent and safe to run on every single container start, not just
# once after an upgrade: skipped entirely once already running as
# 10001 (the normal case, every start after the one-time fixup), and a
# no-op `chown` when ownership already matches. No separate
# first-run/migration-already-done tracking needed.
fix_documents_ownership_and_drop_privileges() {
    if [ "$(id -u)" != "0" ]; then
        # Already running as the non-root app user -- either this image
        # never ran as root in the first place, or (far more likely)
        # we're the re-exec'd process below, already past the fixup.
        return 0
    fi

    if [ -d /data/documents ]; then
        current_owner_uid="$(stat -c '%u' /data/documents)"
    else
        mkdir -p /data/documents
        current_owner_uid=""
    fi

    if [ "${current_owner_uid}" != "10001" ]; then
        echo "[entrypoint] /data/documents is owned by uid ${current_owner_uid:-<missing>}, not 10001 -- fixing ownership once (idempotent; see docs/DECISIONS.md W4D-002)..." >&2
        chown -R 10001:10001 /data/documents
    fi

    # W4D-012 (Track D fix round 1 -- a real `docker compose up`
    # regression found post-merge, not caught by this function's own
    # isolated chown/write smoke test): `setpriv` drops uid/gid but
    # never touches `$HOME`, which stays `/root` (inherited from this
    # root context, since neither Dockerfile stage sets a static `USER`
    # any more). asyncpg's connection setup
    # (`_parse_connect_dsn_and_args`/`_dot_postgresql_path`) always
    # probes `$HOME/.postgresql/postgresql.key` for an optional client
    # cert, via `pathlib.Path.exists()` -- which does NOT swallow
    # `PermissionError` the way it swallows `FileNotFoundError` (traced
    # directly into `pathlib`'s own `exists()`/`_ignore_error`, and
    # reproduced directly: `Path('/root/.postgresql/x').exists()` as a
    # non-root, non-member uid raises `PermissionError` outright,
    # because `/root` itself is mode 700 and owned by root -- the uid
    # can't even `stat` past it). With `$HOME` still `/root`, this
    # crashes the API container on every single startup, before it
    # ever attempts to connect to Postgres, confirmed by actually
    # bringing up a real `api` container this way.
    #
    # Point `$HOME` at a path that simply doesn't exist instead:
    # `Path.exists()` returns `False` cleanly for a missing path (no
    # exception at all, confirmed the same way) -- there is no actual
    # need for this directory to exist, since nothing under the
    # dropped-privilege uid ever needs to write there. `/nonexistent`
    # is the conventional name for exactly this (e.g. Debian's own
    # `nobody`/system accounts use it) -- no directory to create, ship,
    # or keep writable in the image.
    export HOME=/nonexistent

    # Re-exec this same script (same argv) as the non-root app user.
    # `setpriv` (util-linux, already present in this base image -- no
    # extra package needed) drops both uid and gid and initializes
    # supplementary groups; everything after this call in the calling
    # script runs as uid/gid 10001. `exec` (both here and in the final
    # `exec "$@"` at the bottom of each caller) carries this shell's
    # exported environment, including the `HOME` just set above,
    # forward into the replaced process -- confirmed directly against
    # a real container.
    exec setpriv --reuid=10001 --regid=10001 --init-groups "$0" "$@"
}

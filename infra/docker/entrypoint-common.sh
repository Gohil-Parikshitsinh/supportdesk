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

    # Re-exec this same script (same argv) as the non-root app user.
    # `setpriv` (util-linux, already present in this base image -- no
    # extra package needed) drops both uid and gid and initializes
    # supplementary groups; everything after this call in the calling
    # script runs as uid/gid 10001.
    exec setpriv --reuid=10001 --regid=10001 --init-groups "$0" "$@"
}

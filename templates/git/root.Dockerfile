COPY --chmod=755 <<'EOF' /usr/local/bin/ssh-agent-ensure
#!/bin/sh
# Ensure a single ssh-agent is running, bound to the persistent socket in the
# ssh_agent volume, with keys loaded. Safe to call repeatedly (from the
# entrypoint and from .bashrc): it is a no-op once the agent is up and keys
# are loaded, so every shell/process in the container shares one agent
# instead of spawning a new one and re-adding keys each time.
mkdir -p "$(dirname "$SSH_AUTH_SOCK")"

ssh-add -l >/dev/null 2>&1
status=$?

if [ "$status" -eq 2 ]; then
    # No agent is listening on the socket yet (first start, or a stale
    # socket left behind by a previous container run).
    rm -f "$SSH_AUTH_SOCK"
    eval "$(ssh-agent -a "$SSH_AUTH_SOCK")" >/dev/null
    status=1
fi

if [ "$status" -eq 1 ]; then
    # Agent is running but has no keys loaded yet.
    grep -rl "PRIVATE" "$HOME/.ssh/" 2>/dev/null | xargs -r ssh-add 2>/dev/null || true
fi
EOF

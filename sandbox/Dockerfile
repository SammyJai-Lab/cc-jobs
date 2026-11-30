# A throwaway box for Claude Code jobs: the repo, a worktree, and nothing else
# from the Mac. No home directory, no ssh keys, no docker socket.
FROM node:22-bookworm

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl git python3 python3-venv tmux ripgrep jq less procps \
      build-essential pkg-config \
 && rm -rf /var/lib/apt/lists/*

RUN npm install -g @anthropic-ai/claude-code

# Claude Code refuses --dangerously-skip-permissions as root, and mounted files
# belong to the Mac user. The container is started with --user <host-uid>, so
# give that uid a writable home for its own config.
RUN mkdir -p /home/job/.claude \
 && printf '%s\n' '{"hasCompletedOnboarding":true,"theme":"dark"}' > /home/job/.claude.json \
 && printf '%s\n' '{"skipDangerousModePermissionPrompt":true}' > /home/job/.claude/settings.json \
 && chmod -R 777 /home/job
ENV HOME=/home/job

WORKDIR /work
CMD ["sleep", "infinity"]

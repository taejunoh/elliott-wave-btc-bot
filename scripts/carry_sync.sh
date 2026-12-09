#!/usr/bin/env bash
# Git side of .github/workflows/carry.yml (docs/carry.md); run from the master checkout.
# Same shape as scripts/paper_sync.sh, for the orphan branch `carry`. Tested against local bare repositories in
# tests/carry/test_sync.py.
#
#   carry_sync.sh checkout
#       Worktree of origin's `carry` branch at $CARRY_DIR (shallow), or an orphan `carry` branch when origin has
#       none (ls-remote exit 2). Any other ls-remote failure fails: a network or auth error must not start a new
#       data branch.
#   carry_sync.sh push RECOMPUTE...
#       Commit everything changed in $CARRY_DIR (the logger only appends lines) and push it to origin's `carry`,
#       3 pushes at most. After a failed push:
#         origin still at our commit's parent (or unreadable) -> push the same commit again after a short wait;
#         origin already at our commit -> the push landed, done;
#         origin moved -> fetch it and rebase our one commit onto it; when the rebase conflicts, reset to origin,
#             run RECOMPUTE (the logger again, which is idempotent), commit and push on top.
#       Exits 0 without a commit when nothing changed; exits non-zero when every push failed.
#
# Environment: CARRY_DIR (required); CARRY_PUSH_BACKOFF = seconds, retry n waits n times this (default 5).
set -euo pipefail

ATTEMPTS=3
NOTHING_TO_COMMIT=3

die() {
  echo "carry_sync: $*" >&2
  exit 1
}

# The sha of origin's carry branch, "" when origin has none; any other ls-remote failure is returned.
origin_carry() {
  local out rc=0
  out=$(git -C "$1" ls-remote --exit-code origin refs/heads/carry) || rc=$?
  case "$rc" in
    0) echo "${out%%[[:space:]]*}" ;;
    2) echo "" ;;
    *) return "$rc" ;;
  esac
}

checkout() {
  local remote rc=0
  remote=$(origin_carry .) || rc=$?
  if [ "$rc" -ne 0 ]; then
    die "git ls-remote origin failed (exit $rc): not starting a new carry branch"
  fi
  if [ -n "$remote" ]; then
    git fetch --no-tags --depth=1 origin +refs/heads/carry:refs/remotes/origin/carry
    git worktree add -B carry "$CARRY_DIR" origin/carry
  else
    echo "origin has no carry branch: starting an orphan one"
    git worktree add --orphan -b carry "$CARRY_DIR"
  fi
}

# 0 = committed, NOTHING_TO_COMMIT = no change, 1 = git error (checked by hand: callers test the status).
commit_data() {
  local rc=0
  git -C "$CARRY_DIR" add -A || return 1
  git -C "$CARRY_DIR" diff --cached --quiet || rc=$?
  case "$rc" in
    0) return "$NOTHING_TO_COMMIT" ;;
    1) ;;
    *) return 1 ;;
  esac
  git -C "$CARRY_DIR" commit -q -m "carry: run $(date -u +%Y-%m-%dT%H:%MZ)" || return 1
}

commit_or_stop() {
  local rc=0
  commit_data || rc=$?
  case "$rc" in
    0) ;;
    "$NOTHING_TO_COMMIT")
      echo "no data change: nothing to push"
      exit 0
      ;;
    *) die "git add / commit failed in $CARRY_DIR" ;;
  esac
}

push() {
  [ "$#" -gt 0 ] || die "usage: carry_sync.sh push RECOMPUTE..."
  local backoff="${CARRY_PUSH_BACKOFF:-5}" attempt head parent remote rc
  commit_or_stop
  for ((attempt = 1; ; attempt++)); do
    if git -C "$CARRY_DIR" push origin HEAD:refs/heads/carry; then
      echo "pushed $(git -C "$CARRY_DIR" rev-parse --short HEAD) to origin/carry (attempt $attempt)"
      return 0
    fi
    head=$(git -C "$CARRY_DIR" rev-parse HEAD)
    parent=$(git -C "$CARRY_DIR" rev-parse -q --verify 'HEAD^' || true) # "" for the first (orphan) commit
    rc=0
    remote=$(origin_carry "$CARRY_DIR") || rc=$?
    if [ "$rc" -eq 0 ] && [ "$remote" = "$head" ]; then
      echo "origin/carry is at our commit: the push landed despite the error"
      return 0
    fi
    if [ "$attempt" -ge "$ATTEMPTS" ]; then
      die "push failed $ATTEMPTS times"
    fi
    if [ "$rc" -ne 0 ] || [ "$remote" = "$parent" ]; then
      echo "push failed (attempt $attempt), origin/carry did not move or is unreadable: push the same commit again"
      sleep "$((backoff * attempt))"
      continue
    fi
    [ -n "$remote" ] && [ -n "$parent" ] || die "origin's carry branch moved under a first commit or disappeared"
    echo "push rejected (attempt $attempt): origin/carry moved to ${remote:0:12}, rebase onto it"
    git -C "$CARRY_DIR" fetch --no-tags --depth=1 origin +refs/heads/carry:refs/remotes/origin/carry
    # replay only our one commit: the shallow history below origin/carry has no common base to walk
    if git -C "$CARRY_DIR" rebase -q --onto origin/carry HEAD~1; then
      continue
    fi
    echo "rebase conflicted: reset to origin/carry and run the logger again"
    git -C "$CARRY_DIR" rebase --abort || true
    git -C "$CARRY_DIR" reset -q --hard origin/carry
    "$@" || die "recompute failed (exit $?)"
    commit_or_stop
  done
}

: "${CARRY_DIR:?CARRY_DIR is not set}"
case "${1:-}" in
  checkout) checkout ;;
  push)
    shift
    push "$@"
    ;;
  *) die "usage: carry_sync.sh checkout | push RECOMPUTE..." ;;
esac

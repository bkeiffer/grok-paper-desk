#!/bin/bash
# Session owner switch for the PAPER runner (Dec 15, 2026). Paper only; never touches KILL/PAUSE/limits.
#   owner.sh status    show who owns the session + cloud heartbeat
#   owner.sh box       ROLLBACK to box-only mode: pushes control/OWNER=box (the cloud job stops its runner and exits within ~20 s),
#                      pulls the cloud's final state, disables the GitHub workflow, sets engine/SESSION_OWNER=box, starts the box runner
#   owner.sh actions   cloud mode: seeds the box ledger/state to the repo, enables the workflow, sets SESSION_OWNER=actions,
#                      stops the box runner (it would exit by itself on its next loop anyway)
D=/workspace/GROK_TRADING_DESK/engine; PYS=python3; REPO=bkeiffer/grok-paper-desk; WF=paper-session.yml
api() { curl -s -o /dev/null -w "%{http_code}" -X PUT -H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/vnd.github+json" "https://api.github.com/repos/$REPO/actions/workflows/$WF/$1"; }
case "$1" in
  status) echo "SESSION_OWNER=$(cat $D/SESSION_OWNER 2>/dev/null || echo box)"; $PYS $D/cloud/box_sync.py ;;
  box)
    $PYS $D/cloud/box_sync.py --owner box || echo "WARNING: could not push control/OWNER=box; the cloud job may still be running"
    echo "waiting 45 s for the cloud job to stop and push its final state..."; sleep 45
    $PYS $D/cloud/box_sync.py --owner box --force-pull   # pull the final cloud state, keep OWNER=box
    echo box > $D/SESSION_OWNER
    echo "disable workflow: HTTP $(api disable)"
    $D/ensure_runner.sh ;;
  actions)
    $PYS $D/cloud/box_sync.py --seed --owner actions || { echo "seed failed; owner unchanged"; exit 1; }
    echo actions > $D/SESSION_OWNER
    echo "enable workflow: HTTP $(api enable)"
    $D/ensure_runner.sh ;;
  *) echo "usage: owner.sh status|box|actions"; exit 2 ;;
esac

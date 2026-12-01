#!/bin/sh
# Initialize a local private remote from this checkout's main branch.
set -eu

if [ "$#" -ne 1 ] || [ -e "$1" ]; then
    printf '%s\n' 'Usage: scripts/init-private-git.sh /path/to/new-private-repo.git' >&2
    exit 2
fi

private_repo=$1
git rev-parse --verify refs/heads/main >/dev/null
umask 077
git init --bare --initial-branch=main "$private_repo"
git push "$private_repo" refs/heads/main:refs/heads/main
git -C "$private_repo" config receive.denyNonFastForwards true
git -C "$private_repo" config receive.denyDeletes true

cat > "$private_repo/hooks/pre-receive" <<'HOOK'
#!/bin/sh
set -eu

while read -r old_oid new_oid ref; do
    if [ "$ref" = refs/heads/main ]; then
        printf '%s\n' 'Direct pushes to private main are disabled. Use a review branch.' >&2
        exit 1
    fi
done
HOOK
chmod u+x "$private_repo/hooks/pre-receive"

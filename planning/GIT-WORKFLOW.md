# Git workflow

The project owner designated `Madhav-Sai/PN` as the shared public repository for synthetic development. The original ZIP and foundation are on `main`. Commit one task at a time with actual verification in [the tracker](PROGRESS.md). Keep credentials and client artifacts outside the checkout. Use synthetic fixtures for committed tests.

For private local work, initialize a separate bare remote in an owner-only location.

```sh
scripts/init-private-git.sh /absolute/path/to/private/PN.git
git remote add private /absolute/path/to/private/PN.git
```

The private remote denies branch deletion, non-fast-forward pushes and direct pushes to `main`. Push task branches for review. After review, the local maintainer verifies the proposed head and fast-forward ancestry, then updates the private `main` using a compare-and-set ref update. Pass the current private `main` SHA as the expected old value to `git update-ref`.

On GitHub, use the recorded review evidence before claiming a task complete. The owner has authorized the current foundation commits on public `main`. Private deployments and any client data require separate approval. Configure hosted branch protection with the owner when the CI check names and review workflow are established.

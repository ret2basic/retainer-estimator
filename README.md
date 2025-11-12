# Retainer Estimator

Python tooling for estimating review effort for pull requests.

## Requirements
- Python 3.9+
- Git repository with the relevant commits fetched locally

## Usage

```bash
# From the repo whose PR you want to evaluate
/path/to/retainer-estimator/pr_nsloc_estimator.py --base <base_sha> --head <head_sha>
```

Defaults assume the current HEAD against `origin/main`:

```bash
/path/to/retainer-estimator/pr_nsloc_estimator.py
```

### Determining base/head
- On the PR page, open the **Commits** tab: copy the first commit SHA as `--base`, the last commit (or latest) as `--head`.
- Locally, after `git fetch`, use `git rev-parse` to get the PR tip and `git merge-base` to identify the base shared with the main branch.

#### When the PR branch is already merged
If `origin/main` already contains the PR tip, diffing against the default base (`origin/main`) yields zero changes. To evaluate the PR anyway:

```bash
# 1. Make sure you have the PR tip locally (replace <pr_sha> if needed)
git fetch origin pull/<pr_number>/head:pr-<pr_number>

# 2. Identify the base automatically
base=$(git merge-base origin/main <pr_sha>)

# If the merge-base equals the PR tip, the branch has already been merged.
# Grab the merge commit on main and select its non-PR parent as the base.
if [ "$base" = "<pr_sha>" ]; then
  merge_commit=$(git rev-list origin/main --merges --ancestry-path <pr_sha>..origin/main | head -n1)
  base=$(git rev-list --max-count=1 --parents "$merge_commit" | awk '{print $2}')
fi
echo "Using base: $base"

# 3. Run the estimator against that range
/path/to/retainer-estimator/pr_nsloc_estimator.py \
  --repo /path/to/repo \
  --base "$base" \
  --head <pr_sha>
```

### Exclusions
The estimator ignores:
- Blank lines, comments, Markdown
- Import/include/use statements
- Files under `tests/`, `test/`, `__tests__`, or filenames containing `_test`, `.test.`, `.spec.`

### Complexity mode
To let an LLM judge complexity:

```bash
/path/to/retainer-estimator/pr_nsloc_estimator.py --complexity llm --base <base> --head <head>
```

The script prints a prompt between `LLM_PROMPT_START`/`LLM_PROMPT_END`. Paste that into your LLM, then re-run with its response:

```bash
/path/to/retainer-estimator/pr_nsloc_estimator.py --complexity llm --llm-response normal
```

### Output
- `Counted nSLOC` – total non-test, non-import lines added
- `Complexity` – either your selected level or the LLM classification
- `Estimated days` – nSLOC divided by 250, rounded up for planning

## Example

```bash
# Evaluate PR range 80c3c42 -> e7e0bed
pr_nsloc_estimator.py --base 80c3c42 --head e7e0bed
```

This prints the estimated nSLOC plus the staffing days at 250 nSLOC/day.

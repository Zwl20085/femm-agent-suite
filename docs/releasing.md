# Releasing femm-studio to PyPI

The suite is published on PyPI as the distribution **`femm-studio`**. Only the distribution name
differs from the repository: the import package is `femm_agent`, the MCP server is `femm`, the
console scripts are `femm-mcp` and `femm-studio`, and the GitHub repository stays
`Zwl20085/femm-agent-suite`.

Uploads are done by `.github/workflows/release.yml` with PyPI
[Trusted Publishing](https://docs.pypi.org/trusted-publishers/) (OpenID Connect): no API token is
stored anywhere. The workflow

- builds in a clean job: version guard (a release tag must be `v` + the `pyproject.toml` version, and
  `femm_agent.__version__` must equal it), the offline tests, `python -m build`,
  `twine check --strict`;
- on a **published GitHub release** uploads the sdist and wheel to **PyPI** (environment `pypi`);
- on **Run workflow** (`workflow_dispatch`, any branch) uploads them to **TestPyPI** (environment
  `testpypi`, `skip-existing`, so a re-run with an unchanged version is a no-op).

Only the two publish jobs get `id-token: write`; everything else runs with `contents: read`.

## One-time setup (repository owner)

1. **GitHub environments.** Repository Settings > Environments > New environment: create `pypi`
   and `testpypi`. Recommended for `pypi`: Deployment branches and tags > Selected > add the tag rule
   `v*`, and add yourself as a required reviewer so every PyPI upload needs one click of approval.
2. **PyPI pending publisher.** Log in at <https://pypi.org>, open your account's **Publishing** page
   (account menu > Your account > Publishing, not a project page: the project does not exist yet),
   and add a pending GitHub publisher with exactly:

   | Field | Value |
   |---|---|
   | PyPI Project Name | `femm-studio` |
   | Owner | `Zwl20085` |
   | Repository name | `femm-agent-suite` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |

   A pending publisher does not reserve the name: if someone else registers `femm-studio` before the
   first upload, the pending publisher is invalidated. Do the first release soon after this step.
3. **TestPyPI pending publisher** (optional, for the dry-run path). TestPyPI is a separate site with
   separate accounts: register at <https://test.pypi.org>, and add the same pending publisher there
   with Environment name `testpypi` (project `femm-studio`, owner `Zwl20085`, repository
   `femm-agent-suite`, workflow `release.yml`).

After the first successful upload each pending publisher becomes a normal trusted publisher of the
project; nothing else has to be configured.

## Per release

1. Merge the release into `main` (the PyPI page loads its images from
   `raw.githubusercontent.com/Zwl20085/femm-agent-suite/main/...`, so they must be on `main`).
2. The version is in three places that `tests/test_versions.py` keeps equal: `pyproject.toml`,
   `src/femm_agent/__init__.py` and `.claude-plugin/plugin.json`; the top `CHANGELOG.md` heading is
   `## X.Y.Z (YYYY-MM-DD)`.
3. Optional dry run: Actions > release > Run workflow on `main`. Check
   <https://test.pypi.org/project/femm-studio/> and, in a fresh virtual environment,
   `pip install -i https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ femm-studio`
   (the dependencies `mcp` and `numpy` come from the real index), then
   `python -m femm_agent --version` and `python -m femm_agent --doctor` (`femm-mcp` takes no flags:
   it starts the stdio server).
4. Create a GitHub release with a **new tag `vX.Y.Z`** on `main` (Releases > Draft a new release),
   paste the CHANGELOG section as notes, and **Publish release**. The workflow runs; approve the
   `pypi` deployment if you set a reviewer. A tag that does not match the pyproject version fails
   the guard before anything is built.
5. Check <https://pypi.org/project/femm-studio/> and `pip install -U femm-studio` in a fresh
   environment.

PyPI never accepts the same version twice: a mistake after upload needs a new version (yank the bad
one on pypi.org if necessary).

## Building locally

```bash
python -m venv /tmp/femm-build && /tmp/femm-build/bin/pip install build twine "readme_renderer[md]"
/tmp/femm-build/bin/python -m build                       # dist/femm_studio-X.Y.Z.tar.gz + .whl
/tmp/femm-build/bin/python -m twine check --strict dist/*
```

The PyPI long description is `README.md` with its relative links and images rewritten to absolute
GitHub URLs at build time (the `hatch-fancy-pypi-readme` substitutions in `pyproject.toml`;
`tests/test_versions.py` checks that no relative target survives). The wheel holds the
`femm_agent` package, `data/` (as `femm_agent/data`), the skills (`femm_agent/skills`) and
`docs/femm5-facts.md`; the sdist is an allowlist without `video/`, the MP4 and the GIFs.

## MCP registry (not done yet, unverified)

The official registry (<https://registry.modelcontextprotocol.io>, in preview) lists servers whose
package is on PyPI. Per its docs
(<https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/package-types.mdx>,
<https://github.com/modelcontextprotocol/registry/blob/main/docs/modelcontextprotocol-io/quickstart.mdx>):

- ownership of a PyPI package is proven by the string `mcp-name: <server name>` in the package
  README; README.md line 1 already carries `<!-- mcp-name: io.github.Zwl20085/femm-agent-suite -->`
  and it survives into the PyPI description;
- with GitHub login the server name must start with `io.github.Zwl20085/`;
- a `server.json` (schema `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`)
  names the package with `"registryType": "pypi"`, `"identifier": "femm-studio"`, its `version` and
  `"transport": {"type": "stdio"}`, optionally `"runtimeHint": "uvx"` and `packageArguments`;
- it is published with `mcp-publisher init`, `mcp-publisher login github`, `mcp-publisher publish`
  after the PyPI upload.

**Blocker:** a registry client starts a PyPI server as `uvx <identifier>` plus `packageArguments`,
and the executable named after the distribution, `femm-studio`, is the web GUI, not the MCP server
(`femm-mcp`). The documented schema shows no field to choose another entry point. So no
`server.json` is shipped until `femm-studio` can start the MCP server (for example a
`femm-studio --mcp` flag passed as a package argument); that is a code change outside this release
step. None of the registry steps above has been run.

"""Reading lockfiles for the versions they pin, at the pinning line."""

from forgemind_api.lockfiles import Pin, key_of, read_lockfiles


def pins(path: str, text: str) -> dict[tuple[str, str], Pin]:
    read = read_lockfiles([(path, text)])
    assert read.unread == ()
    return {key_of(pin.ecosystem, pin.name): pin for pin in read.pins}


def test_package_lock_v3_pins_at_the_version_line() -> None:
    text = """\
{
  "name": "app",
  "lockfileVersion": 3,
  "packages": {
    "": { "name": "app", "version": "1.0.0" },
    "node_modules/hono": {
      "version": "4.6.3",
      "resolved": "https://registry.npmjs.org/hono/-/hono-4.6.3.tgz"
    },
    "node_modules/@scope/kit": {
      "version": "1.2.3"
    }
  }
}
"""
    found = pins("package-lock.json", text)
    assert found[("npm", "hono")].version == "4.6.3"
    assert (
        found[("npm", "hono")].line
        == text.splitlines().index('      "version": "4.6.3",') + 1
    )
    assert found[("npm", "@scope/kit")].version == "1.2.3"
    assert found[("npm", "@scope/kit")].path == "package-lock.json"


def test_pnpm_v9_pins_from_package_keys() -> None:
    text = """\
lockfileVersion: '9.0'

importers:
  .:
    dependencies:
      hono:
        specifier: ^4.0.0
        version: 4.6.3

packages:
  '@scope/kit@1.2.3':
    resolution: {integrity: sha512-abc}

  hono@4.6.3:
    resolution: {integrity: sha512-def}

snapshots:
  hono@4.6.3: {}
"""
    found = pins("pnpm-lock.yaml", text)
    assert found[("npm", "hono")].version == "4.6.3"
    assert found[("npm", "hono")].line == text.splitlines().index("  hono@4.6.3:") + 1
    assert found[("npm", "@scope/kit")].version == "1.2.3"


def test_yarn_classic_pins_at_the_version_line() -> None:
    text = """\
# yarn lockfile v1

hono@^4.0.0:
  version "4.6.3"
  resolved "https://registry.yarnpkg.com/hono/-/hono-4.6.3.tgz"

"@scope/kit@1.2.3":
  version "1.2.3"
"""
    found = pins("yarn.lock", text)
    assert found[("npm", "hono")].version == "4.6.3"
    assert (
        found[("npm", "hono")].line == text.splitlines().index('  version "4.6.3"') + 1
    )
    assert found[("npm", "@scope/kit")].version == "1.2.3"


def test_uv_lock_pins_python_packages() -> None:
    text = """\
version = 1

[[package]]
name = "fastapi"
version = "0.115.0"
source = { registry = "https://pypi.org/simple" }

[[package]]
name = "SQLAlchemy"
version = "2.0.30"
"""
    found = pins("uv.lock", text)
    assert found[("pypi", "fastapi")].version == "0.115.0"
    assert (
        found[("pypi", "fastapi")].line
        == text.splitlines().index('version = "0.115.0"') + 1
    )
    # Normalised: SQLAlchemy and sqlalchemy are the same package.
    assert found[("pypi", "sqlalchemy")].name == "SQLAlchemy"
    assert found[("pypi", "sqlalchemy")].version == "2.0.30"


def test_cargo_lock_pins_crates() -> None:
    text = """\
version = 3

[[package]]
name = "clap"
version = "4.5.20"
source = "registry+https://github.com/rust-lang/crates.io-index"
"""
    found = pins("Cargo.lock", text)
    assert found[("cargo", "clap")].version == "4.5.20"


def test_go_sum_pins_each_module_version_once() -> None:
    text = """\
github.com/go-chi/chi/v5 v5.1.0 h1:acVI1TYaD+hhedDJ3r54HyA6sExp3HfXq7QWEEY/xMw=
github.com/go-chi/chi/v5 v5.1.0/go.mod h1:DslCQbL2OYiznFReuXYUmQ2hGd1aDpCnlMNITLSKoi8=
"""
    found = pins("go.sum", text)
    assert list(found) == [("go", "github.com/go-chi/chi/v5")]
    assert found[("go", "github.com/go-chi/chi/v5")].version == "v5.1.0"
    assert found[("go", "github.com/go-chi/chi/v5")].line == 1


def test_composer_and_gemfile_locks() -> None:
    composer = """\
{
  "packages": [
    { "name": "laravel/framework", "version": "v11.0.0" }
  ],
  "packages-dev": []
}
"""
    gems = """\
GEM
  remote: https://rubygems.org/
  specs:
    rails (7.2.0)
      activesupport (= 7.2.0)

PLATFORMS
  ruby
"""
    assert pins("composer.lock", composer)[("other", "laravel/framework")].version == (
        "11.0.0"
    )
    assert pins("Gemfile.lock", gems)[("other", "rails")].version == "7.2.0"
    assert pins("Gemfile.lock", gems)[("other", "rails")].line == 4


def test_a_binary_or_unread_lockfile_is_named() -> None:
    read = read_lockfiles(
        [
            ("bun.lockb", None),
            ("weird.lock", "not a known lockfile"),
            ("package-lock.json", None),
        ]
    )
    assert read.pins == ()
    assert read.unread == (
        ("bun.lockb", "a binary lockfile this reader does not open"),
        ("weird.lock", "no lockfile format this reader knows"),
        ("package-lock.json", "it could not be opened as text"),
    )


def test_the_first_pin_for_a_package_wins() -> None:
    read = read_lockfiles(
        [
            (
                "package-lock.json",
                """\
{
  "lockfileVersion": 3,
  "packages": {
    "node_modules/hono": { "version": "4.0.0" }
  }
}
""",
            ),
            (
                "apps/web/package-lock.json",
                """\
{
  "lockfileVersion": 3,
  "packages": {
    "node_modules/hono": { "version": "4.9.0" }
  }
}
""",
            ),
        ]
    )
    assert len(read.pins) == 1
    assert read.pins[0].version == "4.0.0"
    assert read.pins[0].path == "package-lock.json"

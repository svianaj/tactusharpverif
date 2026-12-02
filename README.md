# tactus-verify

Wrapper package around [tactus](git@github.com:ACCORD-NWP/tactus.git) that
exposes a console entry point `tactus-verify`. It merges a toml config file on
top of the default tactus config, writes the merged config to an output file
and starts the ecflow suite (by delegating to `tactus case -s`).

## Install

```bash
poetry install
```

The `tactus` dependency is fetched over SSH (`git@github.com:ACCORD-NWP/tactus.git`,
`develop` branch), so you need SSH access to that repository.

## Usage

```bash
tactus-verify -c tactusharpverif_plugin.toml                # merged config written to verify.toml, suite started
tactus-verify -c tactusharpverif_plugin.toml -o myname.toml # custom output file name
```

- `-c` (required): toml config file merged on top of the default tactus config.
- `-o`: output file for the merged config (default `test.toml`; a name not
  ending in `.toml` is treated as a directory by tactus).
- Any other arguments are forwarded to `tactus case`.

The default tactus config is resolved as: `$TACTUS_CONFIG_PATH`, else
`./config.toml`, else the `config.toml` packaged with tactus. Merging, schema
validation, host detection and ecflow suite start are all performed by tactus
itself (equivalent to `tactus case -c <default> -o <out> -s <mycase.toml>`).

## Tactus plug-in

The package registers itself as a tactus plug-in, so tactus finds the tasks in
`tactus_verify/tasks` and the suite definitions in `tactus_verify/suites`:

- `LinkOBSFCTABLES`, `Verification`, `Filesave` (class names lowercased)
- `tactusharpverifSuiteDefinition` (`suite_control.suite_definition`)

`tactus-verify` injects this into the merged config automatically:

```toml
[general.plugin_registry.plugins]
  tactus_verify = "/path/to/dir/containing/tactus_verify"
```

The plug-in name must be the importable package name, since tactus imports
`<name>.tasks.*` / `<name>.suites.*` from `<path>/<name>/{tasks,suites}`. An
explicit `general.plugin_registry` entry in your `-c` config file overrides the
injected path. When driving `tactus` directly instead of `tactus-verify`, add
that section to your own config file.

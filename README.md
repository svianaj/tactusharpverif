# tactus-verify

Wrapper package around [tactus](git@github.com:ACCORD-NWP/tactus.git) that
exposes a console entry point `tactus-verify`. It merges a toml config file on
top of the default tactus config, writes the merged config to an output file
and starts the ecflow suite (by delegating to `tactus case -s`).

## Install
git clone https://github.com/svianaj/tactusharpverif.git
cd tactusharpverif
poetry install

## Quick start
poetry shell
poetry run tactus-verify -c tactusharpverif_plugin.toml
This will launch an ecflow suite to verify the list of experiments specified in tactusharpverif_plugin.toml

## Task description

1. **Verification** writes a run-specific HARP YAML configuration, activates the
   configured R environment, and runs `point_verif.R` for the full forecast
   period.
2. **Filesave** checks that the expected RDS results (and PNGs, when enabled)
   exist, then copies them to ECFS.

An error in configuration, input discovery, environment activation, HARP, or
archiving fails the corresponding task rather than being treated as success.

## Prerequisites

1. Operational HARP scripts. The plugin looks for them in [oper-harp-verif.path]. If it cannot find them, it clones the 
   [oper-harp-verif](https://github.com/harphub/oper-harp-verif) repo there (currently, the latest version of the main branch).
 
2. HARP installation. Currently two options available:
      2.2 Make use of a pre-generated harp module. Currently this is the recommended procedure, only available for ATOS): See MODULE1 & MODULE2 in [submission.types.tactusharpverif_group.MODULES]
      2.1 Custom HARP installation.
   - An isolated `renv`installation can be created by using `renv_harp/isolated_install.sh`; on ATOS, it can be sent as a job to the queue. The
   generated `Setenv` file is then referenced by the plugin configuration and sourced before starting harp scripts. This is activated by setting use_Renv = true in tactusharpverify_plugin.toml, which will source the Setenv file.
   - Alternatively, install HARP (version 0.2.2 or newer) and the extra packages used by the operational scripts, including `here`, `argparse`, `pracma`,
   `pals`, `shinyWidgets`, `cowplot`, `scico`, and `sf`, and make them available
   through the configured R modules.

4. Configure the plugin settings in
   [`tactusharpverif_plugin.toml`](./tactusharpverif_plugin.toml). In particular:
   - `general.case` : A name for the verification exercise. Results will be stored in a folder with this name.
   - `harpverif.verif_home` : Writable root for generated configs, linked FCTABLES, RDS and plots
   - `harpverif.reference` determines which of the models in [harpverif.experiments] is used as a reference (for scorecards). If a list is provided, the name containing `ENS` is selected for ensemble runs, while the other is selected for deterministic runs. At least one suitable reference is required.
   - `harpverif.obs_step` must be a positive whole-hour interval, and the forecast range must be divisible by it so the generated lead-time sequence reaches the forecast end.
   - `harpverif.parameters_sfc` and `harpverif.parameters_ua`: list of surface and upper-air HARP
     parameters to verify. Surface parameters must be non-empty; upper-air may
     be empty. Every name must be present as a top-level entry in
     `set_params_det.R` for deterministic runs or `set_params_eps.R` for
     ensemble runs. Supported upper-air parameters are `Z`, `T`, `Q`, `D`, `S`,
     and `RH`.
   - `harpverif.parallel` controls execution mode. The default `false` runs all parameters
     in one verification task. `true` creates a `Verification` ecFlow family with
     one task per configured surface parameter. The first task is named
     `<first-SFC>_plus_UA` when upper-air parameters are configured; it passes
     the first surface parameter followed by all upper-air parameters to
     `point_verif.R`. Other tasks verify one surface parameter each. Each task
     receives its own Slurm batch allocation, and Filesave waits for all surface
     tasks to complete successfully.
   - `harpverif.obstables_path` : Source of OBSTABLES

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

- `Verification`, `Filesave` (class names lowercased)
- `tactusharpverifSuiteDefinition` (`suite_control.suite_definition`)

`tactus-verify` injects this into the merged config automatically:

```toml
[general.plugin_registry.plugins]
  tactus_verify = "/path/to/dir/containing/tactus_verify"
```

## Misc.

If HARP exits successfully but produces no output for a parameter (for example,
because applicable observation data are unavailable), verification logs a
warning and continues; Filesave skips missing output and archives any results
that were produced. A non-zero HARP exit status still fails the task.

For variables whose units differ between the experiment and references, review
the scaling settings in the selected `set_params_det.R` or `set_params_eps.R`
file. The corresponding operational scaling file is maintained in the HARP
scripts installation under `verification/set_params.R`.

## Visualize verification results on ATOS

After verification has produced RDS and PNG output, launch both HARP Shiny apps
from an ATOS terminal:

```sh
python3 /path/to/tactusharpverif/visualize_verification.py
```

The script reads `harpverif.verif_home` and `oper-harp-verif.path` from the plugin
[`tactusharpverif_plugin.toml`](./tactusharpverif_plugin.toml) by default;
environment variables and the `--verif-home` / `--harpscripts-home` options
override those values.
It also activates the configured R installation before launching either app:
with `use_Renv = true`, it sources `ENV.Renv_conf`; with `use_Renv = false`, it
runs `ENV.R_module_load`.

The script starts the interactive RDS app on port `9999` and the PNG app on
port `9998`. In the ATOS virtual desktop, open Firefox and visit the two URLs
printed by the script. It also prints an SSH port-forwarding command using the
`HOST` environment variable; replace the displayed `<ATOS_HOST>` placeholder
with the ATOS host running the apps if `HOST` is unset. Ports can be changed
with `--dynamic-port PORT` and
`--static-port PORT`; the script checks that the selected ports are distinct
and available. Both apps start browsing at `VERIF_HOME`, so no case name is
required. The script can also receive `--verif-home PATH` and
`--harpscripts-home PATH` instead of the environment variables or TOML values.

App output is logged to `VERIF_HOME/dynamicapp.log` and
`VERIF_HOME/visapp.log`. Keep the ATOS session available while using the apps.

# tactus-verify

Wrapper package around [tactus](git@github.com:ACCORD-NWP/tactus.git) that
exposes a console entry point `tactus-verify`. It merges a toml config file on
top of the default tactus config, writes the merged config to an output file
and starts the ecflow suite (by delegating to `tactus case -s`).

## Install

1. **LinkOBSFCTABLES** waits until the configured post-forecast delay has passed,
   then validates and links experiment and reference FCTABLES into `VERIF_HOME`.
   Forecasts that cross a month boundary are linked month by month.
2. **Verification** writes a run-specific HARP YAML configuration, activates the
   configured R environment, and runs `point_verif.R` for the full forecast
   period.
3. **Filesave** checks that the expected RDS results (and PNGs, when enabled)
   exist, then copies them to ECFS.

An error in configuration, input discovery, environment activation, HARP, or
archiving fails the corresponding task rather than being treated as success.

## Prerequisites

1. Install the operational HARP scripts from
   [oper-harp-verif](https://github.com/harphub/oper-harp-verif). Use the most recent version of the "main" branch.
2. Install the R packages required by those scripts. Several options are available:

   2.1 Custom HARP installation.
   - An isolated `renv`installation can be created by using `renv_harp/isolated_install.sh`; on ATOS, it can be sent as a job to the queue. The
   generated `Setenv` file is then referenced by the plugin configuration and sourced before starting harp scripts. This is activated by setting use_Renv = true in tactusharpverify_plugin.toml, which will source the Setenv file.
   - Alternatively, install HARP (version 0.2.2 or newer) and the extra packages used by the operational scripts, including `here`, `argparse`, `pracma`,
   `pals`, `shinyWidgets`, `cowplot`, `scico`, and `sf`, and make them available
   through the configured R modules.

   2.2 (Activated by default, recommended and only available for ATOS): Make use of a pre-generated harp module. This is activated by setting use_Renv = false in tactusharpverify_plugin.toml, which will use the command set in R_module_load prior to starting any harp script

4. Configure the plugin settings in
   [`tactusharpverif_plugin.toml`](./tactusharpverif_plugin.toml). In particular:
   - `HARPSCRIPTS_HOME` must contain `verification/point_verif.R`.
   - `VERIF_HOME` must be writable by the Tactus task user.
   - `OBSTABLES_PATH` must point to the observation tables.
   - `REFERENCE_MODEL_NAMES` determines which references are used. Names
     containing `ENS` are selected for ensemble runs; other names are selected
     for deterministic runs. At least one suitable reference is required.
   - `REFERENCE_MODEL_PATHS` accepts one shared parent directory or one parent
     per configured reference name. Each parent contains that model's FCTABLES
     directory, unless the parent itself is already named after the model.
   - `OBS_STEP` must be a positive whole-hour interval, and the forecast range
     must be divisible by it so the generated lead-time sequence reaches the
     forecast end.
   - `PARAMETERS_SFC` and `PARAMETERS_UA` in
     `[submission.tactusharpverif_group]` list the surface and upper-air HARP
     parameters to verify. Surface parameters must be non-empty; upper-air may
     be empty. Every name must be present as a top-level entry in
     `set_params_det.R` for deterministic runs or `set_params_eps.R` for
     ensemble runs. Supported upper-air parameters are `Z`, `T`, `Q`, `D`, `S`,
     and `RH`.
   - `PARALLEL` controls execution mode. The default `false` runs all parameters
     in one verification task. `true` creates a `Verification` ecFlow family with
     one task per configured surface parameter. The first task is named
     `<first-SFC>_plus_UA` when upper-air parameters are configured; it passes
     the first surface parameter followed by all upper-air parameters to
     `point_verif.R`. Other tasks verify one surface parameter each. Each task
     receives its own Slurm batch allocation, and Filesave waits for all surface
     tasks to complete successfully.
   - Set `use_Renv` in `[submission.tactusharpverif_group]` to `true` to run
     `source Renv_conf`; `Renv_conf` must then point to a readable shell script
     that activates the required R environment. Set it to `false` to run the
     `R_module_load` shell command under
     `[submission.tactusharpverif_group.ENV]` before HARP. The example module
     command loads the GNU programming environment and HARP.
   - `ECFS_ARCHIVE_RELPATH_HARPOUTPUT` must be a relative ECFS path without
     `..` components.

## Prepare and launch a verification

Use the expanded configuration of the Tactus experiment so that the original
SQLite paths are retained when the verification case is created.

1. Expand the experiment configuration (for example,
   `my_second_test_develop.toml`):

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

## References and output

Reference FCTABLES must be present in the configured model directories before
the linking task starts. The task checks that each selected reference contains
FCTABLE SQLite files and fails if a configured reference is missing or empty.

HARP RDS output and optional plots are written under `VERIF_HOME/<case>/RDSs`
and `VERIF_HOME/<case>/PNGs`; the corresponding `config_files` directory holds
the generated HARP YAML. Filesave copies results to the ECFS path configured by
`ECFS_ARCHIVE_RELPATH_HARPOUTPUT`.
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

The script reads `VERIF_HOME` and `HARPSCRIPTS_HOME` from the plugin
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

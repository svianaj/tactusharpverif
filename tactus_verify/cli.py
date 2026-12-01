"""Console-script entry point for tactus-verify.

Reads a toml config file given with -c, merges it on top of the default
tactus config and writes the merged config to the file given with -o
(default: test.toml), also starting the ecflow suite.

This is done by calling tactus' 'case' implementation
(tactus.commands_functions.create_exp) directly instead of going through
tactus' main entry point. Everything main() normally does before
dispatching to the 'case' command (host detection, config loading, schema
validation, genesis metadata and loglevel setup) is replicated here, and the
arguments are parsed with tactus' own argument parser so that any extra
arguments keep being forwarded to the 'case' command.

Before running the case, this package is registered as a tactus plug-in
(general.plugin_registry) so that tactus discovers the tasks in
tactus_verify/tasks and the suites in tactus_verify/suites.
"""

import argparse
import contextlib
import datetime
import os
import sys
from pathlib import Path

from tactus import GeneralConstants
from tactus.argparse_wrapper import get_args_parser
from tactus.commands_functions import create_exp
from tactus.config_parser import ConfigParserDefaults, ConfigPaths, ParsedConfig
from tactus.host_actions import TactusHost
from tactus.logs import LoggerHandlers, logger

from .plugin import PLUGIN_NAME, PLUGIN_PATH, plugin_registry_modifs

# Enable the tactus logger (normally done by tactus.__main__ on import)
logger.enable(GeneralConstants.PACKAGE_NAME)

DEFAULT_OUTPUT = "test.toml"


def build_tactus_argv(config_file: Path, output_file: str, extra_args=None) -> list:
    """Build the argv representing the tactus 'case' command to run.

    Args:
        config_file (Path): User config file to merge on top of the default.
        output_file (str): Output file for the merged config.
        extra_args (list): Additional arguments forwarded to 'tactus case'.

    Returns:
        list: Arguments for tactus' 'case' command.
    """
    return [
        "case",
        "-c",
        str(ConfigParserDefaults.CONFIG_PATH),
        "-o",
        str(output_file),
        "-s",
        str(config_file),
        *(extra_args or []),
    ]


def run_case_command(tactus_argv: list):
    """Load the config and run tactus' 'case' implementation directly.

    Replicates what tactus.__main__.main() does before dispatching to the
    'case' command, but then calls create_exp() instead of going through
    main().

    Args:
        tactus_argv (list): Arguments for tactus' 'case' command.

    Returns:
        Whatever tactus.commands_functions.create_exp returns (None).
    """
    args = get_args_parser().parse_args(tactus_argv)

    # Evaluate tactus host and config paths
    tactus_host = TactusHost().detect_tactus_host()
    with contextlib.suppress(AttributeError):
        if args.config_data_dir is not None:
            for config_data_dir in args.config_data_dir[::-1]:
                ConfigPaths.CONFIG_DATA_SEARCHPATHS.insert(0, config_data_dir)
    config = ParsedConfig.from_file(
        args.config_file,
        json_schema=ConfigParserDefaults.MAIN_CONFIG_JSON_SCHEMA,
        host=tactus_host,
    )

    with contextlib.suppress(KeyError):
        # Reset default loglevel if specified in the config
        logger.configure(
            handlers=LoggerHandlers(default_level=config["general.loglevel"])
        )

    config = config.copy(
        update={
            "genesis": {
                "command": GeneralConstants.PACKAGE_NAME + " " + " ".join(tactus_argv),
                "package": GeneralConstants.PACKAGE_NAME,
                "version": GeneralConstants.VERSION,
                "time": datetime.datetime.now().isoformat(timespec="seconds"),
                "user": os.environ.get("USER"),
            }
        }
    )

    # Register this package as a tactus plug-in so that tactus discovers the
    # tasks in tactus_verify/tasks and the suites in tactus_verify/suites. The
    # user config file is merged on top of this by tactus' case_setup, hence an
    # explicit general.plugin_registry entry there still takes precedence.
    logger.info(
        "Registering plug-in {} from {}", PLUGIN_NAME, PLUGIN_PATH.as_posix()
    )
    config = config.copy(update=plugin_registry_modifs())

    return create_exp(args, config)


def main(argv=None):
    """Parse -c/-o, then run the merged-config case via create_exp."""
    if argv is None:
        argv = sys.argv[1:]

    parser = argparse.ArgumentParser(
        prog="tactus-verify",
        description=(
            "Merge a toml config file on top of the default tactus config, "
            "write the result to an output file and start the ecflow suite. "
            "Any additional arguments are forwarded to 'tactus case'."
        ),
    )
    parser.add_argument(
        "-c",
        "--config-file",
        required=True,
        type=Path,
        metavar="CONFIG_FILE_PATH",
        help="Path to the toml config file to merge on top of the default tactus config.",
    )
    parser.add_argument(
        "-o",
        "--output",
        dest="output_file",
        default=DEFAULT_OUTPUT,
        metavar="FILENAME",
        help=(
            "Output file for the merged config (default: %(default)s). "
            + "If it does not end with '.toml' it is treated as a directory by tactus."
        ),
    )
    args, extra_args = parser.parse_known_args(argv)

    tactus_argv = build_tactus_argv(args.config_file, args.output_file, extra_args)
    return run_case_command(tactus_argv)


if __name__ == "__main__":
    main()

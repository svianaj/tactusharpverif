"""Configuration and filesystem helpers for the HARP verification tasks."""

import os
import sys
import re
import subprocess
import tempfile
from datetime import datetime, timedelta

import yaml
from tactus.toolbox import Platform
from tactus.logs import logger
from tactus.os_utils import tactusmakedirs

from .plugin import TEMPLATES_PATH

def _raise_walk_error(error):
    """Make os.walk permission and I/O failures visible to the task."""
    raise error


class ConfigHarpverify:
    """Resolve and validate the Tactus and plugin settings used by a run."""

    def __init__(self, config):
        self.config = config
        self.platform = Platform(config)

        self.home = self._configured_path("harpverif.verif_home")
        self.obstables_path = self._configured_path("harpverif.obstables_path")
        self.harpscripts_home = self._install_oper_harp_verif()

        self.use_renv = False
        fcst_type = self._required_setting("harpverif.fcst_type")
        if not isinstance(fcst_type, str) or fcst_type not in {"det", "eps"}:
            raise ValueError(
                "harpverif.fcst_type must be 'det' or 'eps'; "
                f"got {fcst_type!r}"
            )
        self.eps = fcst_type == "eps"
        self.obs_step = self._duration_to_hours(
            self.config.get("harpverif.obs_step", "PT3H")
        )
        if self.obs_step <= 0:
            raise ValueError(
                "harpverif.obs_step must be a positive whole-hour duration; "
                f"got {self.obs_step} hour(s)"
            )
        self.surface_parameters = self.config.get("harpverif.parameters_sfc")
        self.upper_air_parameters = self.config.get("harpverif.parameters_ua",[])
        overlap = set(self.surface_parameters) & set(self.upper_air_parameters)
        if overlap:
            raise ValueError(
                "PARAMETERS_SFC and PARAMETERS_UA must not overlap: "
                + ", ".join(sorted(overlap))
            )
        upper_air_names = {"Z", "T", "Q", "D", "S", "RH"}
        invalid_upper_air = [
            parameter
            for parameter in self.upper_air_parameters
            if parameter not in upper_air_names
        ]
        misclassified_surface = [
            parameter
            for parameter in self.surface_parameters
            if parameter in upper_air_names
        ]
        if invalid_upper_air or misclassified_surface:
            raise ValueError(
                "Upper-air parameters must be configured in PARAMETERS_UA and "
                "surface parameters in PARAMETERS_SFC; "
                f"invalid UA entries: {invalid_upper_air}; "
                f"UA entries in SFC: {misclassified_surface}"
            )
        self.parameters = self.surface_parameters + self.upper_air_parameters
        self.parallel = self.config.get("harpverif.parallel",True)

        self.case = self.config["general.case"]
        if (
            not isinstance(self.case, str)
            or not self.case
            or self.case in {".", ".."}
            or os.path.basename(self.case) != self.case
        ):
            raise ValueError(f"Invalid verification case name: {self.case!r}")

        self.start = self._required_setting("general.times.start")
        start_datetime = self._parse_datetime(self.start, "general.times.start")
        self.forecast_range = self.platform.get_value(
            "general.times.forecast_range"
        )
        configured_end = self.platform.get_value("general.times.end")
        if configured_end not in (None, ""):
            end_datetime = self._parse_datetime(configured_end, "general.times.end")
            duration_seconds = (end_datetime - start_datetime).total_seconds()
            if duration_seconds < 0:
                raise ValueError(
                    "general.times.end must not be earlier than "
                    "general.times.start"
                )
            if duration_seconds % 3600:
                raise ValueError(
                    "general.times.end must be a whole number of hours after "
                    "general.times.start"
                )
            self.forecast_range_nr = int(duration_seconds // 3600)
        else:
            self.forecast_range = self._required_setting(
                "general.times.forecast_range"
            )
            self.forecast_range_nr = self._duration_to_hours( self.forecast_range)
            if self.forecast_range_nr < 0:
                raise ValueError("general.times.forecast_range must not be negative")
            end_datetime = start_datetime + timedelta(hours=self.forecast_range_nr)
        if self.forecast_range_nr % self.obs_step:
            raise ValueError(
                "The verification period must be divisible by OBS_STEP so the "
                "generated HARP lead-time sequence reaches its end"
            )

        self.end = end_datetime.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.startyyyymmddhh = start_datetime.strftime("%Y%m%d%H")
        self.endyyyymmddhh = end_datetime.strftime("%Y%m%d%H")
        self.startyyyy = start_datetime.strftime("%Y")
        self.startmm = start_datetime.strftime("%m")
        self.startdd = start_datetime.strftime("%d")

        self.experiment_name = self._required_setting("extractsqlite.sqlite_model_name")
        if (
            not isinstance(self.experiment_name, str)
            or not self.experiment_name
            or self.experiment_name in {".", ".."}
            or os.path.basename(self.experiment_name) != self.experiment_name
        ):
            raise ValueError(f"Invalid experiment model name: {self.experiment_name!r}")
        sqlite_setting = (
            "extractsqlite.merged_sqlite_path"
            if self.eps
            else "extractsqlite.sqlite_path"
        )
        self.sqlites_exp_path = self._required_setting(sqlite_setting)
        if not isinstance(self.sqlites_exp_path, str):
            raise ValueError(f"{sqlite_setting} must be a filesystem path")

        self.reference_models = self.config.get_as_dict("harpverif.experiments")
        reference_names = list(self.reference_models.keys())
        if not isinstance(reference_names, (list, tuple)) or not reference_names:
            raise ValueError("REFERENCE_MODEL_NAMES must be a non-empty list")
        if any(
            not isinstance(name, str)
            or not name
            or name in {".", ".."}
            or os.path.basename(name) != name
            for name in reference_names
        ):
            raise ValueError("Reference model names must be simple, non-empty names")
        if len(set(reference_names)) != len(reference_names):
            raise ValueError("REFERENCE_MODEL_NAMES must not contain duplicates")
        self.reference_model = self._required_setting("harpverif.reference_model")
        if not isinstance(self.reference_model, str):
            raise ValueError("harpverif.reference_model must be a model name")
        if self.reference_model not in self.reference_models:
            raise ValueError(
                "harpverif.reference_model must match a model in "
                "harpverif.experiments; "
                f"got {self.reference_model!r}"
            )
        self.ref_name = [self.reference_model]
        self.ref_paths = self._reference_paths(
            self.reference_models, self.ref_name
        )

        self.rdss_path = "RDSs"
        self.pngs_path = "PNGs"
        self.templates_path = str(TEMPLATES_PATH)
        self.ecfs_archive_relpath_harpoutput = "wtf"
        self.set_params = os.path.join(
            self.templates_path,
            "set_params_eps.R" if self.eps else "set_params_det.R",
        )
        self._validate_parameters_in_set_params()

        self.config_yaml_filename = os.path.join(
            self.home,
            "config_files",
            self.startyyyy,
            self.startmm,
            self.startdd,
            f"tactus_conf_{self.case}.yml",
        )

    def _required_setting(self, key):
        """Return a required Tactus setting with a useful error on empty values."""
        value = self.platform.get_value(key)
        if value is None or value == "":
            raise ValueError(f"Required configuration setting is missing: {key}")
        return value

    def _configured_path(self, key):
        value = self.platform.substitute(self.config.get(key))
        return os.path.abspath(os.path.expanduser(value))

    def _install_oper_harp_verif(self):
        """Resolve the oper-harp-verif checkout location, fetching it if absent.

        The settings are read from the ``[oper-harp-verif]`` config section,
        which must provide ``path``, ``url`` and ``version``.

        Returns:
            str: Path to the oper-harp-verif directory.

        Raises:
            ValueError: If any of the required settings is missing.
            subprocess.CalledProcessError: If git clone or checkout fails.
        """
        path = self._required_setting("oper-harp-verif.path")
        url = self._required_setting("oper-harp-verif.url")
        version = self._required_setting("oper-harp-verif.version")

        if os.path.isdir(path):
            return path

        unix_group = self.platform.get_platform_value("unix_group")
        parent_dir = os.path.dirname(path) or path
        tactusmakedirs(parent_dir, unixgroup=unix_group)
        subprocess.run(["git", "clone", url, path], check=True)
        subprocess.run(["git", "-C", path, "checkout", version], check=True)
        return path

    def _positive_integer_setting(self, key):
        value = self._required_setting(key)
        if isinstance(value, bool):
            raise ValueError(f"{key} must be a positive integer; got {value!r}")
        try:
            parsed = int(value)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{key} must be a positive integer; got {value!r}") from error
        if parsed <= 0:
            raise ValueError(f"{key} must be a positive integer; got {value!r}")
        return parsed

    def _parameters_setting(self, key, allow_empty=False):
        value = self._required_setting(key)
        if (
            not isinstance(value, (list, tuple))
            or (not value and not allow_empty)
        ):
            expected = "a list" if allow_empty else "a non-empty list"
            raise ValueError(f"{key} must be {expected}")
        if any(
            not isinstance(parameter, str)
            or not parameter
            or "," in parameter
            or any(character.isspace() for character in parameter)
            for parameter in value
        ):
            raise ValueError(
                f"{key} entries must be non-empty parameter names without commas or whitespace"
            )
        if len(set(value)) != len(value):
            raise ValueError(f"{key} must not contain duplicates")
        return list(value)

    def parameters_for_task(self, parameter=None):
        """Return parameters for one task or the complete serial run."""
        if parameter is None:
            if not self.surface_parameters:
                raise ValueError(
                    "At least one surface parameter is required to verify upper-air parameters"
                )
            return (
                self.surface_parameters[:1]
                + self.upper_air_parameters
                + self.surface_parameters[1:]
            )
        if parameter not in self.surface_parameters:
            raise ValueError(
                f"Verification task parameter {parameter!r} is not configured "
                "in PARAMETERS_SFC"
            )
        if parameter == self.surface_parameters[0]:
            return [parameter, *self.upper_air_parameters]
        return [parameter]

    def _boolean_setting(self, key):
        value = self._required_setting(key)
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false; got {value!r}")
        return value

    def _validate_parameters_in_set_params(self):
        if not os.path.isfile(self.set_params):
            raise FileNotFoundError(
                f"HARP parameter scaling file not found: {self.set_params}"
            )

        try:
            with open(self.set_params, "r", encoding="utf-8") as parameter_file:
                contents = parameter_file.read()
        except OSError as error:
            raise OSError(
                f"Could not read HARP parameter scaling file: {self.set_params}"
            ) from error

        configured = set(
            re.findall(r"(?m)^    ([A-Za-z][A-Za-z0-9_]*)\s*=\s*list\(", contents)
        )
        missing = [parameter for parameter in self.parameters if parameter not in configured]
        if missing:
            verification_type = "ensemble" if self.eps else "deterministic"
            raise ValueError(
                f"Configured verification parameters missing from "
                f"{os.path.basename(self.set_params)} "
                f"for {verification_type} verification: {', '.join(missing)}"
            )

    @staticmethod
    def _parse_datetime(value, setting):
        try:
            return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"{setting} must use the UTC format YYYY-MM-DDTHH:MM:SSZ; got {value!r}"
            ) from error

    @staticmethod
    def _duration_to_hours(value):
        """Convert an ISO 8601 duration to a whole number of hours."""
        if not isinstance(value, str):
            raise ValueError(
                f"{value} must be an ISO 8601 duration string; got {value!r}"
            )
        match = re.fullmatch(
            r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?"
            r"(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?",
            value,
        )
        if not match or not any(match.groups()):
            raise ValueError(
                f"{value} must be an ISO 8601 duration such as P1DT12H; "
                f"got {value!r}"
            )
        if "T" in value and not any(match.group(5, 6, 7)):
            raise ValueError(
                f"{value} has an empty time part in the duration; "
                f"got {value!r}"
            )
        if match.group(1) or match.group(2):
            raise ValueError(
                f"{value} must not contain years or months, which cannot be "
                f"converted to a fixed number of hours; got {value!r}"
            )
        years, months, weeks, days, hours, minutes, seconds = (
            int(part or 0) for part in match.groups()
        )
        total_seconds = (
            (days + weeks * 7) * 86400 + hours * 3600 + minutes * 60 + seconds
        )
        if total_seconds % 3600:
            raise ValueError(
                f"{value} must be representable as a whole number of hours; "
                f"got {value!r}"
            )
        return total_seconds // 3600

    def _reference_paths(self, reference_models, selected_reference_names):
        """Map configured reference names to their source FCTABLES directories."""
        paths = list(reference_models.values())
        if not paths:
            paths = [
                self._required_setting(
                    "submission.tactusharpverif_group.ENV.REF_SQLITES"
                )
            ]
        if not isinstance(paths, (list, tuple)) or len(paths) not in (
            1,
            len(paths),
        ):
            raise ValueError(
                "REFERENCE_MODEL_PATHS must contain one shared root or one root per "
                "configured reference model"
            )

        reference_paths = {}
        for index, name in enumerate(reference_models.keys()):
            if name not in selected_reference_names:
                continue
            root = paths[0] if len(paths) == 1 else paths[index]
            if not isinstance(root, str) or not root:
                raise ValueError(f"Invalid reference path for {name}: {root!r}")
            root = os.path.abspath(os.path.expanduser(root))
            reference_paths[name] = (
                root if os.path.basename(os.path.normpath(root)) == name
                else os.path.join(root, name)
            )
        return reference_paths

    @staticmethod
    def iter_files(directory):
        """Yield files recursively and propagate traversal errors."""
        for root, _, filenames in os.walk(directory, onerror=_raise_walk_error):
            for filename in filenames:
                yield os.path.join(root, filename)

    def write_config_yml(self, write=True):
        """Load the selected HARP template and populate this run's paths and dates."""
        template_name = "tactus_conf_eps.yml" if self.eps else "tactus_conf_det.yml"
        config_template = os.path.join(self.templates_path, template_name)
        if not os.path.isfile(config_template):
            raise FileNotFoundError(f"HARP configuration template not found: {config_template}")

        with open(config_template, encoding="utf-8") as stream:
            exp_args = yaml.safe_load(stream)
        if not isinstance(exp_args, dict) or not all(
            isinstance(exp_args.get(section), dict)
            for section in ("verif", "post", "scorecards")
        ):
            raise ValueError(f"Invalid HARP configuration template: {config_template}")

        # HARP consumes model lists in reference-first order, with the experiment last.
        experiments = list(self.ref_name) # + [self.experiment_name]
        paths = [self.reference_models[x] for x in self.ref_name]

        #self.platform.add_macro({"YYYY": "{YYYY}", "MM": "{MM}", "HH": "{HH}"})
        #sqlite_template = self.config["extractsqlite.sqlite_template"].replace("PP", "parameter")
        #paths.append(os.path.join(self._required_setting("extractsqlite.sqlite_path"),sqlite_template))

        exp_args["verif"]["fcst_model"] = experiments
        exp_args["verif"]["project_name"] = [self.case]
        exp_args["verif"]["lead_time"] = (
            f"seq(0,{self.forecast_range_nr},{self.obs_step})"
        )
        exp_args["verif"]["obs_path"] = [self.obstables_path]
        exp_args["verif"]["verif_path"] = [
            os.path.join(self.home, self.case, self.rdss_path)
        ]
        exp_args["post"]["plot_output"] = [
            os.path.join(self.home, self.case, self.pngs_path)
        ]
        exp_args["verif"]["fcst_path"] = ""
        exp_args["verif"]["fcst_template"] = paths
        exp_args["scorecards"]["ref_model"] = self.reference_model
        exp_args["scorecards"]["fcst_model"] = [self.experiment_name]
        if write:
            self.save_yaml(self.config_yaml_filename, exp_args)
            logger.info("Wrote HARP configuration to {}", self.config_yaml_filename)
        return self.config_yaml_filename, exp_args

    @staticmethod
    def save_yaml(config_file, data):
        """Atomically write a YAML file so consumers never see a partial config."""
        config_dir = os.path.dirname(config_file) or "."
        os.makedirs(config_dir, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=config_dir,
                prefix=".tactus_conf_",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temporary_path = stream.name
                yaml.safe_dump(data, stream, default_flow_style=False, sort_keys=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, config_file)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.remove(temporary_path)

    @staticmethod
    def replicate_structure_to_ec(origin_path, ec_base_path):
        """Copy a non-empty local directory tree to ECFS, failing on any command error."""
        if not os.path.isdir(origin_path):
            raise FileNotFoundError(f"Local archive source directory not found: {origin_path}")

        copied_files = 0
        for dirpath, dirnames, filenames in os.walk(
            origin_path, onerror=_raise_walk_error
        ):
            dirnames.sort()
            filenames.sort()
            rel_dir = os.path.relpath(dirpath, origin_path)
            ec_target_dir = (
                ec_base_path if rel_dir == "." else os.path.join(ec_base_path, rel_dir)
            )
            ec_target_dir = ec_target_dir.replace("\\", "/")

            check = subprocess.run(
                ["els", ec_target_dir],
                capture_output=True,
                text=True,
                check=False,
            )
            if check.returncode == 1:
                subprocess.run(["emkdir", "-p", ec_target_dir], check=True)
                logger.info("Created ECFS directory {}", ec_target_dir)
            elif check.returncode != 0:
                raise subprocess.CalledProcessError(
                    check.returncode, check.args, check.stdout, check.stderr
                )

            for filename in filenames:
                local_file = os.path.join(dirpath, filename)
                ec_target_file = os.path.join(ec_target_dir, filename).replace("\\", "/")
                subprocess.run(["ecp", local_file, ec_target_file], check=True)
                copied_files += 1
                logger.debug("Copied %s to %s", local_file, ec_target_file)

        if copied_files == 0:
            raise FileNotFoundError(f"No files found to archive under {origin_path}")
        logger.info(
            "Archived {} files from {} to {}",
            copied_files,
            origin_path,
            ec_base_path,
        )

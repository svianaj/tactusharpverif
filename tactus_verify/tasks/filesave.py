"""Archive completed HARP results to ECFS."""

import os
import posixpath

from tactus.tasks.base import Task
from tactus.tasks.archive import ArchiveTask
from tactus.logs import logger

from ..methods import ConfigHarpverify

class Filesave(ArchiveTask):
    """Archving task for verification output."""

    def __init__(self, config):
        """Construct object.

        Args:
            config (ParsedConfig): Configuration
        """
        ArchiveTask.__init__(self, config, "harpverif")

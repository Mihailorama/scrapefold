"""Keep editable installs pointed at the checkout."""

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        if version == "editable":
            # A forced copy in site-packages shadows the dev-mode-dirs path.
            self.build_config.force_include.clear()

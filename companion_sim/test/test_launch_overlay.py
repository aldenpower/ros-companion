"""Integration test: launch `companion_overlay` and use it over ROS.

Needs a Wayland session whose compositor supports layer-shell
(Hyprland, Sway, KDE), and gtk4-layer-shell. Without them it is skipped
(the unit tests still run);
scripts/headless-test.sh provides a headless one, as CI does.
"""

import os
import sys
import unittest

import launch_testing
import pytest

sys.path.insert(0, os.path.dirname(__file__))   # for _companion_launch

from _companion_launch import (CompanionChecks, ExitChecks,  # noqa: E402
                               make_test_description, needs_layer_shell,
                               needs_wayland)


@pytest.mark.launch_test
@needs_wayland
@needs_layer_shell
def generate_test_description():
    return make_test_description('companion_node')


class TestOverlay(CompanionChecks, unittest.TestCase):
    pass


@launch_testing.post_shutdown_test()
class TestOverlayExit(ExitChecks, unittest.TestCase):
    pass

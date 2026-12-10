"""Analyzer plugins. See ``ala.analyzers.base`` for the contract."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ala.analyzers.anr import AnrAnalyzer
from ala.analyzers.base import AnalysisContext, Analyzer, BaseAnalyzer
from ala.analyzers.boot import BootAnalyzer
from ala.analyzers.dumpsys import DumpsysAnalyzer
from ala.analyzers.java_crash import JavaCrashAnalyzer
from ala.analyzers.kernel import KernelAnalyzer
from ala.analyzers.logd import LoggingAnalyzer
from ala.analyzers.memory import LmkAnalyzer
from ala.analyzers.native_crash import NativeCrashAnalyzer
from ala.analyzers.process import ProcessAnalyzer
from ala.analyzers.selinux import SelinuxAnalyzer
from ala.analyzers.system import SystemServerAnalyzer

if TYPE_CHECKING:
    from ala.rules import Rule


def default_analyzers(rules: list[Rule] | None = None) -> list[Analyzer]:
    """Fresh instances of all built-in analyzers (they keep per-run state).

    ``rules`` are the YAML rules to run; by default the built-in ones plus ``ALA_RULES``.
    """
    from ala.rules import RuleAnalyzer, load_rules

    return [
        JavaCrashAnalyzer(),
        NativeCrashAnalyzer(),
        AnrAnalyzer(),
        SystemServerAnalyzer(),
        LmkAnalyzer(),
        ProcessAnalyzer(),
        BootAnalyzer(),
        LoggingAnalyzer(),
        DumpsysAnalyzer(),
        KernelAnalyzer(),
        SelinuxAnalyzer(),
        RuleAnalyzer(load_rules() if rules is None else rules),
    ]


__all__ = [
    "AnalysisContext",
    "Analyzer",
    "BaseAnalyzer",
    "default_analyzers",
]

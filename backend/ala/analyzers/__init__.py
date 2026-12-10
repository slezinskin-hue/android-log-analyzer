"""Analyzer plugins. See ``ala.analyzers.base`` for the contract."""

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
from ala.analyzers.system import SystemServerAnalyzer


def default_analyzers() -> list[Analyzer]:
    """Fresh instances of all built-in analyzers (they keep per-run state)."""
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
    ]


__all__ = [
    "AnalysisContext",
    "Analyzer",
    "BaseAnalyzer",
    "default_analyzers",
]

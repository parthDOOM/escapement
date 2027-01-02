"""Escapement for someone with a device, a file or a failing driver: projects, checks and a simulated other end.

    from escapement import Project, Simulator
    project = Project.open("my-device")
    project.check().require_checked()
    run = Simulator().run(project)
    run.require_expected()
"""
from .problems import Problem

__version__ = "0.1.0"
__all__ = ["TEMPLATES", "Problem", "Project", "Simulator", "__version__", "identity"]
_WHERE = {"TEMPLATES": "catalog", "Project": "project", "Simulator": "scenarios", "identity": "_home"}


def __getattr__(name):
    """The rest is imported when it is asked for, so that a damaged installation can still say what is wrong with it."""
    if name not in _WHERE:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module
    return getattr(import_module(f".{_WHERE[name]}", __name__), name)

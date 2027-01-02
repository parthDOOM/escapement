"""From a project to an image, and what has been shown about that image. A `Checked` is about one project, one image,
one clock and one set of tools, and says so."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import _ready  # noqa: F401
from . import __version__
from ._home import ROOT, firmware, identity
from .problems import Problem

import escproof  # noqa: E402
from escasm import AsmError, assemble, load_isa  # noqa: E402
from escasm.asm import AssertFailed  # noqa: E402
from escert import INF, certify  # noqa: E402


def target():
    """The design the image is for. The host's protocol version does not tell designs apart, so it is not in here."""
    return {"design": "Escapement 4.0", "isa": str(load_isa().version), "isa_sha256": identity()["files"]["isa/isa.yaml"]}


@dataclass
class Checked:
    """The image and its record: `build`, `timing` and `admission` are separate answers."""
    project: object
    source: str
    image: object
    build: dict
    timing: dict
    admission: dict
    made_with: dict = field(default_factory=dict)
    digest: str = ""

    @property
    def record(self):
        p = self.project
        return {"project": {"name": p.name, "template": p.template.id, "sha256": self.digest}, "clock_hz": p.clock_hz,
                "target": target(), "tools": self.made_with, "build": self.build, "timing": self.timing,
                "admission": self.admission}

    def require_checked(self):
        """Every context's timing holds for any input, or a Problem."""
        if self.timing["status"] != "CHECKED":
            worst = next((c for c in self.timing["contexts"] if c["status"] != "CHECKED"), None)
            raise Problem("timing.not-checked", "the timing of this image is not established", field="project",
                          actual=f"context {worst['context']}: {worst['status']} {worst.get('reason', '')}".strip()
                          if worst else "a context without a result",
                          next="choose another clock or setting; an image that is not CHECKED is not run")
        return self

    def require_admitted(self):
        if self.admission["status"] != "ADMITTED":
            raise Problem("admission.refused", "the independent checker does not admit this image", field="project",
                          actual=f"{self.admission['status']}: {self.admission['reason']}",
                          next="simulate it; an image can go to a board only if it is admitted")
        return self


def assembled(project):
    """(source, image). The source includes packaged programs only."""
    t = project.template
    source = f"; {t.title}, from project.json\n" + t.source(project)
    if project.data is not None:
        source += "".join(f".tape {a}, {v}\n" for a, v in enumerate(project.data))
    try:
        image = assemble(source, base_dir=firmware(t.firmware).parent if t.firmware else None, name="project.asm")
        image.check()
    except AssertFailed as e:
        raise Problem("build.refused", "the program refuses these values", field="project.clock_hz", actual=str(e),
                      next=_another_clock(project)) from None
    except (AsmError, ValueError) as e:
        raise Problem("tool.assembler", "the source made from this project does not assemble", actual=str(e)) from None
    running = tuple(k for k, on in enumerate(image.ctx_enable) if on)
    if running != t.contexts:
        raise Problem("tool.contexts", "the image does not run the template's contexts", expected=t.contexts, actual=running)
    return source, image


def _another_clock(project):
    """The template's own clock, but only if this project builds and is CHECKED with it."""
    hz = project.template.clock[2]
    if hz == project.clock_hz:
        return None
    try:
        project.changed(clock_hz=hz).check().require_checked()
    except Problem:
        return None
    return f"this project works at {hz:,} Hz"


def _timing(image, contexts):
    """escert on every context. A context without a result counts as not established."""
    try:
        certs = {c.ctx: c for c in certify(image)}
    except Exception as e:                                       # a checker that breaks has shown nothing
        return {"status": "ERROR", "contexts": [], "reason": f"{type(e).__name__}: {e}"}
    out = []
    for k in contexts:
        c = certs.get(k)
        row = {"context": k, "status": c.status if c else "MISSING"}
        if c:
            row |= {"events": c.events, "min_lead_ticks": int(c.min_lead) if c.min_lead < INF else None}
            if c.findings:
                f = c.findings[0]
                row["reason"] = f"{f.kind} {f.note}".strip() + f", {image.lines.get(f.pc, f'address {f.pc}')}"
            notes = [*c.notes, *(() if c.replies_on_time else ("a packet may be left out",))]
            if notes:
                row["notes"] = notes
        out.append(row)
    good = bool(out) and set(certs) == set(contexts) and all(r["status"] == "CHECKED" for r in out)
    return {"status": "CHECKED" if good else "NOT_CHECKED", "contexts": out,
            "scope": "every pin event of these contexts is queued ahead of its deadline, for any input; not what is sent"}


def _admission(image, clock_hz):
    """The small second checker, which takes nothing that the first one says for granted."""
    try:
        escproof.admit(image, escproof.certify(image, clock_hz), clock_hz)
    except escproof.Rejected as e:
        why = str(e)
        return {"status": "UNSUPPORTED" if "outside the supported subset" in why else "NOT_PROVED", "reason": why}
    except Exception as e:
        return {"status": "ERROR", "reason": f"{type(e).__name__}: {e}"}
    return {"status": "ADMITTED", "scope": "the same property, by a small checker that reads only the image and its certificate"}


def check(project):
    source, image = assembled(project)
    bound = escproof.binding(image, project.clock_hz)
    build = {"status": "BUILT", "image_sha256": bound["image_sha256"], "words": image.used_words,
             "contexts": list(project.template.contexts), "pins": project.pins,
             "tape_words": len(set(image.tape_used)), "source": f"{project.template.firmware} with project.json's values" if project.template.firmware else f"made from {project.definition_file}"}
    tools = {"escapement": __version__, "digest": identity()["digest"]}
    return Checked(project, source, image, build, _timing(image, project.template.contexts),
                   _admission(image, project.clock_hz), tools, project.digest)


def outdated(record, checked):
    """What an earlier record has that is not so now: [(name, then, now)]. A verdict is never carried over."""
    now, out = checked.record, []
    for name in ("project.sha256", "project.template", "clock_hz", "target.design", "target.isa", "target.isa_sha256",
                 "tools.digest", "build.image_sha256", "timing.status", "admission.status"):
        a, b = record, now
        for k in name.split("."):
            a, b = a.get(k) if isinstance(a, dict) else None, b[k]
        if a != b:
            out.append((name, a, b))
    return out


__all__ = ["ROOT", "Checked", "assembled", "check", "outdated", "target"]

# escapement

Emulate a peripheral, or test a driver against one, on the [Escapement](https://github.com/parthDOOM/escapement)
protocol chip. A project is a folder with a few settings, your data and what you expect to see. The package builds the
chip's program for it, checks its timing for every input, and runs it in a simulator against a model of the other end.

```sh
esc new uart-send my-uart
esc simulate my-uart
```

```python
from escapement import Project, Simulator

run = Simulator().run(Project.open("my-uart"))
run.require_expected()
```

`esc simulate` leaves with status 1 if the other end saw something else than the project expects. `python -m
escapement` is the same as `esc`. It needs Python 3.10 or later and PyYAML, and no hardware. With
`escapement-sdk[board]` and an FPGA board, `esc deploy` takes an admitted project there.

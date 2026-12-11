# pimon

btop-style system monitor for Raspberry Pi, with VideoCore GPU usage
(read from the v3d perfmon cycle counter), Tokyo Night colors, and
btop tty-style shaded-block graphs.

Shows CPU (per-core), GPU (usage / core & v3d clock / temp / throttling),
memory, network (up/down graphs + totals since boot), storage
(disk, ~/muse-work, ~/agy) and top processes.

## Install

```bash
git clone https://github.com/suzu9ga/pimon.git
cd pimon
./install.sh
pimon
```

Requires Python 3 (standard library only) and a Raspberry Pi with
`vcgencmd`. Press `q` to quit.

## License

MIT

# pimon

Raspberry Pi向けのbtop風システムモニタ。VideoCore GPUの使用率
（v3d perfmonのサイクルカウンタから取得）、ネオンカラー、
btopのtty描画風の網掛けブロックグラフを表示します。

A btop-style system monitor for Raspberry Pi, with VideoCore GPU usage
(read from the v3d perfmon cycle counter), neon colors, and
btop tty-style shaded-block graphs.

CPU（コア別）、GPU（使用率／コア・v3dクロック／温度／スロットリング）、
メモリ、ネットワーク（上り・下りグラフ＋起動時からの累計）、
ストレージ（ディスク全体、~/Downloads）、プロセス上位を表示します。

Shows CPU (per-core), GPU (usage / core & v3d clock / temp / throttling),
memory, network (up/down graphs + totals since boot), storage
(disk, ~/Downloads) and top processes.

## インストール / Install

```bash
git clone https://github.com/suzu9ga/pimon.git
cd pimon
./install.sh
pimon
```

Python 3（標準ライブラリのみ）と `vcgencmd` が使えるRaspberry Piが必要です。
終了は `q` キー。

Requires Python 3 (standard library only) and a Raspberry Pi with
`vcgencmd`. Press `q` to quit.

## 動作確認環境 / Tested on

Raspberry Pi 4 Model B（4GB）でのみ動作確認しています。
他のモデルでは未確認です。

Only tested on Raspberry Pi 4 Model B (4GB).
Not verified on other models.

## ライセンス / License

MIT

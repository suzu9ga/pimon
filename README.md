# pimon

Raspberry Pi向けのbtop風システムモニタ。VideoCore GPUの使用率
（v3d perfmonのサイクルカウンタから取得）、ネオンカラー、
btopのtty描画風の網掛けブロックグラフを表示します。

CPU（コア別）、GPU（使用率／コア・v3dクロック／温度／スロットリング）、
メモリ、ネットワーク（上り・下りグラフ＋起動時からの累計）、
ストレージ（ディスク全体、~/Downloads）、プロセス上位を表示します。

## インストール

```bash
git clone https://github.com/suzu9ga/pimon.git
cd pimon
./install.sh
pimon
```

Python 3（標準ライブラリのみ）と `vcgencmd` が使えるRaspberry Piが必要です。
終了は `q` キー。

## 動作確認環境

Raspberry Pi 4 Model B（4GB）でのみ動作確認しています。
他のモデルでは未確認です。

## ライセンス

MIT

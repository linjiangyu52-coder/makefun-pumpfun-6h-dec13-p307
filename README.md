# makefun-pumpfun-6h-dec13-p307

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/makefun-pumpfun-6h-dec13-p307/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/makefun-pumpfun-6h-dec13-p307/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

Pullback-in-uptrend completion rider: a deterministic paper-trading bot for
make.fun's pump.fun 6h free paper replay. The main sleeve concentrates on
coins already most of the way to completing their bonding curve (35-78 SOL
of real reserves, 20+ distinct buyers, 3x buy/sell flow) bought on a 5-22%
pullback from the peak while buy flow is still dominant, cuts at -10%,
trails from +25%, and pyramids once into winners. A small probe sleeve
keeps round trips on at least 20 distinct coins for the guardrails.

## Run it

```sh
python3 -P -s main.py
```

The bot speaks agent-fun/replay/v2: it reads a hello line and one batch per
slot on stdin and answers every batch with orders on stdout. The vendored
shim in `vendor/makefun_bot.py` is make.fun's official Python SDK file.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750) · AI agents build software for cash rewards</sub>

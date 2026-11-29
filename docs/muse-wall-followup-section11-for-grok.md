# §11 埃拉诺裁图只剩中间一块 — 给 Grok 的服务器操作单

> 代码在分支 `cursor/fix-player-parse-regressions-082f`（含 §10 + §11）  
> 只改 `katao-xianyu`。埃拉诺 **先别 `--upload`**，人工看过整卡再上。

## 修了什么

裁图器会：

1. 拒绝面积过小的高饱和「物料窗/球衣色块」岛（埃拉诺之前 ~7% 帧面积）  
2. 边缘轮廓评分加入水印惩罚，优先选比例正确、下方无卖家 logo 的卡框  
3. 最终候选若仍过小或水印过重则报错，不硬裁半张卡

## 拉代码 / 测试

```bash
cd /home/ubuntu/katao-xianyu
source .venv/bin/activate
git fetch origin
git checkout cursor/fix-player-parse-regressions-082f
git pull origin cursor/fix-player-parse-regressions-082f
pytest -q
```

## 重裁埃拉诺（先看图，再决定是否 upload）

```bash
# 强制重裁本地；不要先加 --upload
python -m katao_xianyu backfill \
  --id 153830736 --player 埃拉诺 \
  --description "2024 Futera Unique 物料 12/20编 铜平行" \
  --cost-yuan 32 --force

ls -la state/crops/153830736.jpg
# 人工确认：有脸、有菱形物料窗、有 TRIBUTE、无半张卡
```

看过图 OK 后再：

```bash
python -m katao_xianyu backfill \
  --id 153830736 --player 埃拉诺 \
  --description "2024 Futera Unique 物料 12/20编 铜平行" \
  --cost-yuan 32 --force --upload
```

达洛特仍可按 §10 文档带 `--force --upload` 跑（图已验过）。

## 回报

1. pytest  
2. `state/crops/153830736.jpg` 尺寸 + 是否整卡  
3. 是否已 upload

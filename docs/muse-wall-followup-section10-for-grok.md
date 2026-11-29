# §10 球员误认回归修复 — 给 Grok 的服务器操作单

> 代码分支：`cursor/fix-player-parse-regressions-082f`（基于 main `bb56f82`）  
> 只改 `katao-xianyu`。不要改 `.env`、不要动墙 / katao-bid / katao-cj。

## 修了什么

1. 球员解析：平行/套系/代号（Press Proof、PZ、FIFA、Unique、传奇签、铜平行…）不再当球员；英文名前缀噪声会剥掉。  
2. `backfill --player`：**一律覆盖**解析结果。  
3. `backfill --force`：除重裁缓存外，**人工确认后**可接受 watermark-mat 校验失败的裁图（达洛特那张用这个）。

## 拉代码

```bash
cd /home/ubuntu/katao-xianyu
source .venv/bin/activate
git fetch origin
git checkout cursor/fix-player-parse-regressions-082f
git pull origin cursor/fix-player-parse-regressions-082f
pytest -q
# 期望全绿（开发机 37 passed）
```

若 GitHub 仍连不上：过会儿再 `git fetch`；或从能访问 GitHub 的机器打包 scp。

## 重生成旧 13 条草稿

**注意：佩佩已上架那条不要拿新草稿重上闲鱼**；只更新墙上的 listing-drafts。

```bash
python -m katao_xianyu sync-wall-drafts
python -m katao_xianyu draft --id 153802898   # 佩佩：球员应是 Pepe/佩佩，不是 Press Proof
python -m katao_xianyu draft --id 153792249   # 希门尼斯：无 PZ 前缀
python -m katao_xianyu draft --id 154199708   # 皮克：无 FIFA 前缀
```

抽查 `state/listing-drafts.json` 球员字段，不得再出现平行名/套系名当球员。

## 补录残留

```bash
# 埃拉诺（此前球员 Unique）
python -m katao_xianyu backfill \
  --id 153830736 --player 埃拉诺 \
  --description "2024 Futera Unique 物料 12/20编 铜平行" \
  --cost-yuan 32 --upload --force

# 达洛特（此前 watermark-heavy；黑子已看过原图干净）
python -m katao_xianyu backfill \
  --id 153189819 --player 达洛特 \
  --description "2026 Topps Finest 签字蓝折 24/150" \
  --cost-yuan 75 --upload --force
```

`--upload` 需 OSS 已配置；若用户未批准上传，先去掉 `--upload` 只落本地 crop + draft。

## 回报

1. commit / pytest  
2. 佩佩、希门尼斯、皮克、埃拉诺、达洛特 五张标题/球员  
3. `listing-drafts.json` ready 条数  
4. 是否用了 `--upload` / `--force`

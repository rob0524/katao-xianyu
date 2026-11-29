# katao-xianyu → muse 墙：服务器部署与验收操作单（给 Grok）

> 日期口径：2026-11-29（上海时间）  
> 本单只改 / 只验 **katao-xianyu**。不要动墙、不要动 `katao-bid` / `katao-cj` / `xianyujianlou`。  
> 代码已在 GitHub：`rob0524/katao-xianyu` 分支 `cursor/muse-wall-feed-writeback-082f`（提交 `44d9d94`）。

---

## 0. 目标（你要达成什么）

让 muse 墙能读到每张中标卡的上架饲料：

- 图（裁切后本地路径；有 OSS 时还有公网 URL）
- 标题 / 介绍（从 `auction_title` 解析 identity，不再是纯 itemId / 横杠）
- 成交价、闲鱼价（成交价 × 1.5）
- 状态写入 `state/listing-drafts.json`，墙按这个文件显示并调上架

本阶段**默认只做只读饲料补齐 + 本地裁图 + 回写 JSON**。  
**未经用户当次明确点头，禁止：**

- `create-unpublished`
- `prepare-image --upload`
- 改 `.env`（含 `PRICE_MARKUP_RATIO`，现网已是 1.5）
- 提交密钥、改墙、改竞拍仓

---

## 1. 服务器现状（不要重复瞎查目录大搬家）

| 项 | 值 |
| --- | --- |
| 仓库目录 | `/home/ubuntu/katao-xianyu/` |
| 虚拟环境 | `/home/ubuntu/katao-xianyu/.venv` |
| 入口 | `python -m katao_xianyu <命令>` |
| 结果目录（`.env` 已配好） | `XIANYUJIANLOU_RESULTS_DIR=/home/ubuntu/katao-task-runner/results` |
| runs 目录 | `XIANYUJIANLOU_RUNS_DIR=/home/ubuntu/katao-task-runner/runs` |
| 墙回写文件（新） | `/home/ubuntu/katao-xianyu/state/listing-drafts.json` |
| 防重文件（旧/另用） | `/home/ubuntu/katao-xianyu/state/listing-state.json` |
| 裁切图目录 | `/home/ubuntu/katao-xianyu/state/crops/` |

已知断点（改代码就是为修这个）：

- `list-wins` 里多数卡 `source_image_url` 空、`identity` 空
- `runs/*/list.json` 不存在
- 但 `auction_title` 文本是全的

---

## 2. 拉代码

在服务器执行：

```bash
cd /home/ubuntu/katao-xianyu
source .venv/bin/activate

git remote -v
git fetch origin
git checkout cursor/muse-wall-feed-writeback-082f
git pull origin cursor/muse-wall-feed-writeback-082f
git log -1 --oneline
# 期望看到：44d9d94 Feed muse wall: parse auction titles, jqimg images, listing-drafts writeback.
```

若本地有未提交改动，先 `git status`；**不要用 force 覆盖用户未备份的本地改动**，有冲突先停下来问用户。

依赖若缺再装（一般已有）：

```bash
pip install -e ".[dev]"
```

---

## 3. 只读验收命令（按顺序跑）

### 3.1 单元测试

```bash
cd /home/ubuntu/katao-xianyu
source .venv/bin/activate
pytest -q
```

期望：全绿（开发机上为 25 passed）。

### 3.2 list-wins（确认饲料已补）

```bash
python -m katao_xianyu list-wins
```

检查：

- `count` 仍约为 **13**（以输出为准）
- 抽查罗德里 `153912665`：
  - `auction_title` 仍有完整文本
  - `identity.year/brand/series/player` **不再全空**
  - `source_image_url` **不再为空**（应是卡淘 CDN，`jqimg` 路径）
  - `cost_yuan` ≈ 292

### 3.3 draft（标题/介绍/价格 + 自动回写）

```bash
python -m katao_xianyu draft --id 153912665
```

检查 JSON：

- `title` **不是**纯数字 `153912665`
- `content` 里年份/品牌/系列/球员 **不是** `—`
- `price_yuan` = **438**（292 × 1.5）
- `wall_draft.status` 至少为 `draft` 或 `ready`
- `listing_drafts_path` 指向 `.../state/listing-drafts.json`

再对剩余卡批量（或用全量同步）：

```bash
# 推荐：一次重建全部墙饲料
python -m katao_xianyu sync-wall-drafts
```

### 3.4 prepare-image（本地裁图，禁止 --upload）

```bash
python -m katao_xianyu prepare-image --id 153912665 --force
ls -la state/crops/153912665.jpg
```

检查：

- 命令成功，打出 `local_path`
- 文件存在且大小 > 0
- `wall_draft` 里出现 `crop_path`
- 若尚无公网 `image_url`，`status` 可以仍是 `draft`，`missing` 里可含说明；**不要为了凑 ready 去 --upload**

可对 13 张循环（仍然不要 `--upload`）：

```bash
python - <<'PY'
import json, subprocess, sys
out = subprocess.check_output([sys.executable, "-m", "katao_xianyu", "list-wins"], text=True)
wins = json.loads(out)["wins"]
for w in wins:
    eid = w["external_id"]
    print("prepare", eid, flush=True)
    subprocess.check_call([sys.executable, "-m", "katao_xianyu", "prepare-image", "--id", eid, "--force"])
print("done", len(wins))
PY

python -m katao_xianyu sync-wall-drafts
```

### 3.5 检查回写文件

```bash
python - <<'PY'
import json
from pathlib import Path
p = Path("/home/ubuntu/katao-xianyu/state/listing-drafts.json")
data = json.loads(p.read_text(encoding="utf-8"))
print("updated_at", data.get("updated_at"))
print("count", len(data.get("drafts") or []))
for d in data.get("drafts") or []:
    print(d.get("item_id"), d.get("batch"), d.get("status"), d.get("deal_price_yuan"), d.get("xianyu_price_yuan"), d.get("missing"))
PY
```

期望：

- 13 条都在
- 罗德里：`deal_price_yuan=292`，`xianyu_price_yuan=438`
- 缺项的 `status=draft` 且有 `missing`；**不要编标题编图**

---

## 4. 墙侧调用口径（写进你给用户的回报即可，本阶段可不执行上架）

正式上架命令（**仅当用户明确说可以上架时**）：

```bash
python -m katao_xianyu create-unpublished --id <itemId> --title-prefix ""
```

注意：

- 必须带 `--title-prefix ""`，否则默认标题前缀是 `[测试]`
- 输出只有结构化 JSON（成功/失败、`goofish_product_id`、`wall_draft`），不要把 SDK 原始 stdout 回显给墙
- 会写 `listing-state.json` 防重，并更新 `listing-drafts.json` 的 `status=listed`

试单建议：先用一张卡、保留默认 `[测试]` 前缀跑一次，确认建商品结果后，把「建完是草稿还是直接可售」写进验收回报。**试单前必须再问用户。**

---

## 5. 禁区（再强调）

1. **不许改 `.env`**
2. **不许**在用户点头前跑 `create-unpublished` / `prepare-image --upload`
3. **不许**动墙代码、muse 墙 artifact、`katao-bid`、`katao-cj`、`xianyujianlou`
4. **不许**编造球员名、标题、图片；解析失败就留空并标 `missing`
5. **不许**把 `.env`、token、授权信息贴进聊天或提交进 git

---

## 6. 你完成后必须回报给用户的内容

用短列表即可：

1. 当前 commit：`git log -1 --oneline`
2. `pytest` 结果
3. `list-wins` 的 `count` + 罗德里 `153912665` 的 identity / source_image_url / cost
4. `draft --id 153912665` 的 title、price_yuan
5. `state/crops/` 里成功裁了几张
6. `state/listing-drafts.json` 的路径、条数、各 status 计数（ready/draft/failed/listed）
7. 是否执行过上架 / OSS 上传（默认应为：**否**）
8. 若有失败：精确命令 + 报错原文（不要带密钥）

---

## 7. 13 张卡参考（以服务器 `list-wins` 为准）

BAJIAO57（已核对）：

| 卡 | itemId | 成交价 | 闲鱼价 ×1.5 |
| --- | --- | --- | --- |
| 罗德里 2021 Immaculate 89/99 物料签字 | 153912665 | ¥292 | ¥438 |
| 安东尼 2025 Topps 欧冠 20/99 银折物料签字 | 153882661 | ¥96.80 | ¥145.20 |
| 马延达 2026 Topps Royalty 王权 RC 22/99 签字 | 153839344 | ¥71.09 | ¥106.64 |
| 佩佩 2015 Donruss 元年 45/199 | 153802898 | ¥23 | ¥34.50 |
| 何塞·希门尼斯 2022 Prizm 世界杯签字 | 153792249 | ¥24 | ¥36 |

BAJIAO58（5）/ BAJIAO59（3）：以 `list-wins` 输出为准（58：穆勒、皮克、恩佐、罗尔弗、迭戈·卡洛斯；59：坎塞洛、布伦纳、伊萨克），**不要凭记忆写 itemId**。

---

## 8. 代码改动摘要（方便你对照行为）

- `domain/auction_title_parse.py`：从拍卖标题解析 identity  
- `infrastructure/cardhobby_item_page.py`：商品页 `jqimg`  
- `infrastructure/live_json_source.py`：空 identity/image 时自动补齐  
- `infrastructure/json_listing_drafts.py` + `application/write_wall_draft.py`：墙回写  
- CLI 新命令：`sync-wall-drafts`  
- `draft` / `prepare-image` / `create-unpublished` 会 upsert `listing-drafts.json`

详细产品说明见仓库根目录 `README.md`。

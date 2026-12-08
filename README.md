# katao-xianyu

把 **xianyujianlou / katao-bid LIVE 中标** 通过闲管家官方 API 上架到闲鱼，并把可上架信息回写给 **muse 墙**。

本项目**不建 PostgreSQL**。当前结算侧经常没有 `runs/*/list.json`，`live-summary` 里的 `source_image_url` / `identity` 也常为空，但 **`auction_title` 文本是全的**。饲料在本仓内补齐：标题解析 identity + 卡淘商品页 `jqimg` 取主图。

## 分层架构

依赖只向内：`interfaces → application → domain`，`infrastructure` 实现 application 端口。

```text
src/katao_xianyu/
  domain/           # 实体、标题/定价/标题解析纯函数（无 I/O）
  application/      # 用例 + ports（Protocol）
  infrastructure/   # LIVE JSON、卡淘商品页、listing-*.json、Goofish SDK、.env
  interfaces/       # CLI 组合根（日后可加 HTTP）
```

| 层 | 职责 |
| --- | --- |
| domain | `WonCard` / `ListingDraft`；`listing_copy` 模板 + `build_title` / `build_content`；`suggest_price_fen` / `parse_identity_from_auction_title` |
| application | `ListPendingWins` / `BuildDraft` / `PrepareListingImage` / `BackfillListing` / `PublishListing` / `ProbeShop` / `WallDraftWriter` |
| infrastructure | `LiveJsonWinSource` / `CardHobbyItemPageClient` / `OpenCvCardCropper` / `JsonListingDraftsStore` / `GoofishGateway` |
| interfaces | `cli.py`：装依赖、调用例 |

禁止：`domain` 读文件或调 HTTP；`interfaces` 直接拼业务规则或直接 import `goofish_api`。

## 饲料来源（muse 墙依赖这些）

1. **identity**：优先 `runs/*/list.json`（若存在）；否则从 `auction_title` 解析 year/brand/series/player/编号/签字物料。解析不到的字段留空，不编造。  
2. **图片**：优先 summary/list 已有 image；否则抓取 `https://www.cardhobby.com.cn/market/item/{id}` 的 `jqimg` 主图（墙补图同款路径）。再经 OpenCV 裁切去周边水印。  
3. **回写文件**：`state/listing-drafts.json`（与防重用的 `listing-state.json` 分开）。`draft` / `prepare-image` / `create-unpublished` / `backfill` 成功后自动 upsert；也可用 `sync-wall-drafts` 全量重建（会保留 `source=backfill` 的老卡行）。  
4. **文案**：`domain/listing_copy.py` 管标题/介绍模板；标题上限 **60**（闲管家计字，中文算 2）；「卡品如图，不退不换」写在描述里；编号只写印量（`/99`），介绍不带商家编码；`outer_id` 仍传 itemId。

`listing-drafts.json` 字段：

```json
{
  "version": 1,
  "updated_at": "2026-11-29T10:00:00+08:00",
  "drafts": [
    {
      "item_id": "153912665",
      "batch": "BAJIAO57",
      "title": "…",
      "content": "…",
      "deal_price_yuan": 292.0,
      "xianyu_price_yuan": 438.0,
      "image_url": "https://…",
      "crop_path": "state/crops/153912665.jpg",
      "status": "ready",
      "goofish_product_id": null,
      "listed_at": null
    }
  ]
}
```

`status`：`draft`（缺图或缺身份，带 `missing`）/ `ready` / `listed` / `failed`（带 `error`）。  
闲鱼价 = 成交价 × `PRICE_MARKUP_RATIO`（现网已是 1.5），取整沿用 `suggest_price_fen`。

## 上架调用口径（给墙）

```bash
python -m katao_xianyu create-unpublished --id <itemId> --title-prefix ""
# 墙上已定稿时，可覆盖标题/介绍/价格：
python -m katao_xianyu create-unpublished --id <itemId> --title-prefix "" \
  --title "…" --content "…" --price-yuan 438
```

- 正式上架必须传 `--title-prefix ""`；默认仍加 `[测试]`。  
- `--title` / `--content` / `--price-yuan` 可把墙上定稿原样喂进闲鱼（程序默认从结算现算，不读 listing-drafts）。  
- 命令只输出**结构化 JSON**（成功/失败、闲鱼商品 ID、wall_draft），不回显 SDK 原始 stdout（避免 token 泄露）。  
- 流程：裁图上传 → `create_product` → **`product_publish` 直接上架** → 写 `listing-state.json` 防重，并更新 `listing-drafts.json`。  
- 只要建到闲管家「待发布」、不上架：加 `--no-publish`。  
- Goofish 上架接口是异步的，App / 闲鱼侧可见可能稍有延迟。  
- 已有 `goofish_product_id` 的记录重试时只补上架，不再 `create_product`。

## 周转改价

上架起价 = 成交价 × 1.5。每满 48 小时仍无相关订单，售价 × 0.9，不低于成本地板（默认就是成交价，可用 `COST_FLOOR_EXTRA_FEN` 加一截）。满 7 天仍无订单则下架。有待付款/已付款订单时冻结，不改价也不下架。

```bash
python -m katao_xianyu scan-aging --dry-run
python -m katao_xianyu scan-aging
python -m katao_xianyu scan-aging --id 153912665
python -m katao_xianyu scan-aging --dry-run --now 2026-12-15T10:00:00+08:00
```

建议每小时跑一次。同一 48 小时窗口重复跑不会连打两次九折。`--dry-run` 只打印计划，不改线上、不写状态。

## 快速开始

```powershell
cd D:\katao-xianyu
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env
# 编辑 .env：填入 GOOFISH_APP_KEY / GOOFISH_APP_SECRET / 店铺与类目等
```

```powershell
python -m katao_xianyu probe
python -m katao_xianyu list-wins
python -m katao_xianyu draft --id 153912665
python -m katao_xianyu prepare-image --id 153912665 --force
python -m katao_xianyu sync-wall-drafts
# 配置 IMAGE_OSS_* 后：
python -m katao_xianyu prepare-image --id 153912665 --upload
# 老卡补录（无 live-summary 时）：
python -m katao_xianyu backfill --id 153189819 --player 达洛特 --description "2026 Topps Finest 签字蓝折 24/150" --cost-yuan 75 --upload
# 正式上架（墙侧）：
python -m katao_xianyu create-unpublished --id 153912665 --title-prefix ""
```

## 商品图（卡面裁切）

卡淘原图常有「拔脚」等周边水印，**禁止直接当闲鱼主图**。

1. OpenCV 检出卡面（饱和度投影 + 卡面掩膜 + 轮廓；方向校验防竖卡被转横）→ `state/crops/{id}.jpg`。框略留边，避免切掉卡缘；卡外的「拔脚」类白字和绿/黑布边会剥掉。裁完宽高比明显不像 2.5:3.5（竖或横）则报错，不上传。`prepare-image --force` / `backfill --force` 在人工确认后可接受 watermark-heavy 结果，但异常宽高比仍然拒绝。  
2. **只有**加 `--upload` 才会上传 OSS；配了 OSS 也不会在本地重裁时自动覆盖 CDN。  
3. `create-unpublished` **只**用裁切后的公网 URL；未配置 OSS 或裁切失败则报错，不回退原图  

局限：水印若盖在**卡面正中**，裁切去不掉，需留空标注，不要硬编一张图。

## 配置

见 [.env.example](.env.example)。密钥只放本地 `.env`，不要提交。

- `XIANYUJIANLOU_RESULTS_DIR`：含 `*-LIVE/live-summary.json`
- `XIANYUJIANLOU_RUNS_DIR`：可选；有 `*/list.json` 时优先补 image / identity
- `LISTING_DRAFTS_PATH`：默认 `state/listing-drafts.json`（墙读这个）
- `LISTING_STATE_PATH`：默认 `state/listing-state.json`（防重）
- `GOOFISH_CHANNEL_CAT_ID` / `GOOFISH_SP_BIZ_TYPE`：Phase 0 `probe --categories` 后写入
- `IMAGE_OSS_*`：裁切图公网托管（发布前必填）
- `PRICE_MARKUP_RATIO`：现网 1.5，不要随便改
- `REPRICE_INTERVAL_HOURS` / `REPRICE_DISCOUNT` / `AGING_DOWN_SHELF_DAYS` / `COST_FLOOR_EXTRA_FEN`：周转改价

## 测试

```powershell
pytest
```

## 阶段

1. Phase 0：`probe` + 类目冻结 + 饲料补齐 + 卡面裁切 + `create-unpublished` + 墙回写  
2. 墙按钮调 `create-unpublished --title-prefix ""`；防重靠 `listing-state.json`  
3. 后续：订单同步、标题增强

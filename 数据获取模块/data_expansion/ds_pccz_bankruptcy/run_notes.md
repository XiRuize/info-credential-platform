# ds_pccz_bankruptcy · 运行记录

## 命令

```bash
python 数据获取模块/data_expansion/ds_pccz_bankruptcy/fetch_ds_pccz_bankruptcy.py --limit 8 --workers 4   # 试跑
python 数据获取模块/data_expansion/ds_pccz_bankruptcy/fetch_ds_pccz_bankruptcy.py --workers 5             # 全量
python 数据获取模块/data_expansion/ds_pccz_bankruptcy/fetch_ds_pccz_bankruptcy.py --resume --workers 6    # 补跑失败
```

## 过程

1. 首页 `pccz.court.gov.cn` 200；列表页 `pcgg/ggdh` 的 JS 显示接口为 `POST pcgg/ggindex`（仅按栏目）与 `POST pcgg/gglb`（带检索参数）。
   试 `wsmc=` 无效，读 `getSearchParams()` 得知标题参数是 **`cbt`**，且必带 `wslx=0&ajlx=999`。
2. 单次请求约 0.2 s，多线程 5 并发全量 6,193 家约 16 分钟。
3. 第一轮结果暴露出三个问题并已修（见“坑”）：
   - `publish_date` 混入“1小时前 / 26分钟前”；
   - `likely_issuer` 把“申请人/分行/债权提及”误判为发行人自身；
   - 179 家因 **HTTP 307** 失败（重定向未跟随）→ `--resume` 补跑后 `errors=0`。
4. 汇总：6,193 家全部检索成功；命中公司 **88 家**、公告 **736 条**、原件 121 个；`likely_issuer=true` 5 家 9 条。

## 结果

- rows=736，files=121，dir_sha256=`f1e3dd45827b7eb3bda874c66745b99e7c52dd9918e77f8c09758f89308e58ef`
- 日期 2018-11-02 ~ 2026-12-18
- 公告类型：破产案件 572、强制清算案件 93、破产审查案件 35、强制清算申请审查案件 35、强制清算上诉案件 1
- 命中最多（均为简称歧义/债权提及）：农产品 30、北方国际 30、华联商厦 30、新世界 30、张家界 30、模塑科技 30、华联控股 30

## 踩坑

1. **检索参数名**：不是 `wsmc` 而是 `cbt`（标题）。用错参数时接口仍返回 200 但 `共计 0 件`，很容易误以为“这家公司没有破产记录”。
2. **相对时间**：列表页新公告显示“1小时前/26分钟前/昨天”，必须按抓取时刻归一成日期，否则时间序列/衰减计算会被字符串污染。
3. **307 重定向**：并发时部分请求返回 307，urllib 不会自动重发 POST；已在 `post_form` 中读 `Location` 重发，`--resume` 支持断点补跑（按 coverage 跳过 ok）。
4. **归属判定必须保守**：`破产` 站点会命中“申请人中国银行股份有限公司固始支行申请破产清算一案”这类债权人公告。初版仅看“全称是否在标题”会把中国银行、中信银行算成自身破产；改为“案号后第一主体段 + 排除申请人/债权/分行/支行”后只剩 5 家，且人工核对标题合理（亚太实业重整、炼石航空预重整、天邦食品招募重整投资人）。

## 自检

- rows==manifest.rows（736）✅；6,193 家 coverage 全部 `status=ok` ✅；原件 121 个 SHA-256 全对 ✅；`dir_sha256` 一致 ✅；`raw_ref` 空值 0 ✅。

# yt-live-chat-analyse-py

由 Java + PostgreSQL 项目重构而来的 **Flask + SQLite** 版本。

- HTML 层本次不迁移，原静态资源已完整拷贝到 `static/`，可直接运行。
- Web 接口与 Java 版行为保持一致（字段名、返回结构、权限规则）。
- 弹幕下载从 `cmd` 调用改为 `import chat_downloader` 直接调用。
- 直播信息获取从 `curl` 抓网页改为 YouTube Data API v3。

---

## 1. 目录结构

```
yt-live-chat-analyse-py/
├── app.py                      # 启动入口
├── config.py                   # 全局统一配置（所有开关、常量、路径都在这里）
├── requirements.txt            # 运行依赖
├── requirements-dev.txt        # 迁移 / 测试依赖
├── sql/
│   ├── schema.sql              # SQLite 建表语句（每个年度库通用）
│   ├── schema_fts.sql          # 可选：FTS5 全文索引 + 同步触发器
│   └── test_data.sql           # 测试数据（带 @schema 注释指定分发到哪个库）
├── scripts/
│   ├── init_db.py              # 建库 + 导入测试数据 + 创建默认管理员
│   ├── migrate_from_pg.py      # PostgreSQL -> SQLite 迁移（千万级适用）
│   ├── google_api_update_liveinfo.py  # 用 YouTube API 批量补全直播信息
│   └── smoke_test.py           # 接口冒烟测试
├── data/                       # 运行时生成的 SQLite 文件（gitignore）
├── static/                     # 原 Java 项目的 HTML/JS/CSS，未做修改
├── docs/
│   └── MIGRATION.md            # 完整数据迁移方案（重点文档）
└── yt_live_chat_analyse/       # 应用主包
    ├── __init__.py             # Flask 应用工厂
    ├── api/                    # 路由层（对应 Java controller）
    ├── auth/                   # JWT 登录、权限装饰器
    ├── common/                 # 统一响应、异常、访问日志
    ├── db/                     # 按年路由的连接管理、SQL 封装
    ├── integrations/           # chat_downloader / YouTube API
    ├── services/               # 业务逻辑（对应 Java service）
    └── utils/                  # 时间、验证码、字幕、ASS 弹幕
```

---

## 2. 快速开始

```bash
# 1) 安装依赖
pip install -r requirements.txt

# 2) 初始化数据库（建表 + 测试数据）
python scripts/init_db.py

# 3) 启动服务
python app.py
```

打开 `http://localhost`，默认管理员账号：

```
用户名：admin
密码：admin123
```

> 生产环境请务必通过环境变量修改 JWT 密钥，并立即修改默认密码。

验证接口是否正常：

```bash
python scripts/smoke_test.py
```

---

## 3. 配置说明

所有配置集中在 `config.py`，支持环境变量覆盖：

| 环境变量 | 说明 | 默认值 |
| --- | --- | --- |
| `YLC_DATA_DIR` | SQLite 文件目录 | `./data` |
| `YLC_JWT_SECRET` | JWT 签名密钥 | 开发用默认值（生产必须改） |
| `YLC_YOUTUBE_API_KEY` | YouTube Data API v3 Key | 空 |
| `YLC_PROXY` | 代理地址 | 空 |
| `YLC_COOKIE_PATH` | chat_downloader cookies 文件 | 空 |
| `YLC_HOST` / `YLC_PORT` | 监听地址与端口 | `0.0.0.0` / `80` |
| `YLC_LOG_LEVEL` | 日志级别 | `INFO` |

---

## 4. 数据库设计

### 4.1 按年分文件

沿用 Java 版「每年一个 tab 页」的查询方式，用 `X-Schema` 请求头选择数据库：

| 前端 schema | SQLite 文件 | 对应 Java 数据源 |
| --- | --- | --- |
| 2026（默认） | `yt_live_chat_analyse.sqlite3` | `yt_live_chat_analyse` |
| 2025 | `yt_live_chat_analyse_2025.sqlite3` | `yt_live_chat_analyse_2025` |
| 2024 … 2021 | `yt_live_chat_analyse_2024.sqlite3` … | 同名库 |
| et | `yt_live_chat_analyse_et.sqlite3` | `yt_live_chat_analyse_et` |

每个库都有完整表结构，这样切换年份时所有查询（直播信息、弹幕、字幕、用户统计）都落在对应年份库，行为与原版一致。登录接口 `/api/auth` 固定使用主库。

### 4.2 性能优化点

- **WAL 模式 + busy_timeout**：读写并发时不互相阻塞。
- **timestamp 唯一索引**：替代原版 `NOT EXISTS` 判重，插入用 `INSERT OR IGNORE`。
- **复合索引**：`(live_date, timestamp)` 覆盖按日期 + 时间排序的高频查询。
- **FTS5 trigram**：替代 PostgreSQL 的 GIN 全文索引，支持中文子串搜索；
  导入完千万级数据后再执行 `python scripts/init_db.py --fts` 建立（对空库不推荐先建，会拖慢导入）。
- **分页上限**：`config.MAX_PAGE_SIZE` 限制最大每页条数，避免深分页拖垮数据库。

---

## 5. 接口清单

所有 `/api/*` 接口都需要 `Authorization: Bearer <token>`（除登录和验证码）。

| 路径 | 权限 | 说明 |
| --- | --- | --- |
| `/api/auth/login` | 公开 | 登录，返回 token 在 `msg` |
| `/api/auth/captcha` | 公开 | SVG 验证码 |
| `/api/auth/queryList` | admin | 用户列表 |
| `/api/auth/createUser` | admin | 新建用户 |
| `/api/auth/updateUserInfo` | admin | 修改用户 |
| `/api/auth/changePassword` | 登录 | 修改密码 |
| `/api/liveInfo/queryListBySelector` | 登录 | 直播日期下拉框 |
| `/api/liveInfo/queryList` | admin/benny | 直播列表（分页） |
| `/api/liveInfo/queryListById` | 登录 | 按 id 查询并刷新弹幕数 |
| `/api/liveInfo/queryLiveInfo` | 登录 | 单条直播信息 |
| `/api/liveInfo/queryPrevLiveInfo` | 登录 | 7 天前日期 |
| `/api/liveInfo/addLiveInfo` | admin | 新增直播（支持 json 导入） |
| `/api/liveInfo/updateLiveInfo` | admin | 更新直播信息 |
| `/api/liveInfo/getLiveInfo` | 登录 | YouTube API 获取直播信息 |
| `/api/liveInfo/downloadChatData` | admin | 后台下载弹幕 |
| `/api/liveInfo/stopDownload` | admin | 停止下载 / 更新状态 |
| `/api/liveInfo/downloadBullet` | admin | 生成 ASS 弹幕内容 |
| `/api/liveInfo/downloadBulletFile` | 登录 | 下载 ASS 文件 |
| `/api/liveInfo/importSrt` | admin | 导入字幕 |
| `/api/liveInfo/queryImgUrl` | 登录 | 查询图片重定向地址 |
| `/api/liveChat/queryList` | 登录 | 弹幕列表（分页） |
| `/api/liveChat/queryLiveChatDetail` | 登录 | 弹幕上下文 |
| `/api/liveChat/queryEmotes` | 登录 | 表情列表 |
| `/api/liveChat/addLiveChat` | admin | 新增弹幕 |
| `/api/liveChat/addLiveChatJson` | admin | 导入弹幕 JSON |
| `/api/authorInfo/queryListBySelector` | 登录 | 作者下拉框 |
| `/api/authorInfo/queryList` | 登录 | 作者列表（分页） |
| `/api/authorInfo/queryAuthorInfo` | 登录 | 作者详情 |
| `/api/srtInfo/queryList` | 登录 | 字幕列表（分页） |
| `/api/srtInfo/querySrtDetail` | 登录 | 字幕上下文 |
| `/api/analyse/queryHotList` | 登录 | 热门弹幕分析 |
| `/api/analyse/queryHotListDetail` | 登录 | 热门区间弹幕明细 |
| `/api/userStats/queryActiveUsers` | 登录 | 活跃统计：按 author_id 分组统计时间范围内发言次数 |
| `/api/userStats/queryAuthorByDate` | 登录 | 某用户按直播日期的发言统计（带直播地址） |
| `/api/userStats/queryNameSuggestions` | 登录 | 用户名下拉联想（本年度 Top10 / 实时搜索） |
| `/api/userStats/queryAuthorsByName` | 登录 | 按用户名查所有可能的 author_id（重名确认） |
| `/api/userStats/queryAuthorMessages` | 登录 | 某 author_id 的全部发言（倒序分页） |
| `/api/userStats/queryWordCloud` | 登录 | 某 author_id 的发言词云 |

返回结构沿用 Java 版 `Result`：

```json
{ "code": 200, "msg": "success", "count": 0, "data": null }
```

列表 / 分页接口的 `code` 为 `0`（layui 表格要求），`data` 为数组，`count` 为总条数。

**字段命名**：数据库列用下划线（`live_date`），所有接口返回统一转成驼峰（`liveDate`），与原 Java 版一致。转换在 `common/json_provider.py` 全局完成，内部代码仍按数据库列名读取，不受影响。同时关闭了 `ensure_ascii`，中文直接输出（不转义成 `\uXXXX`），日志里的响应片段也同步显示为中文。

### 请求日志

每个请求都会记录，对齐 Java 的 `LoggingFilter`：

- 文件 `log/access.log`：按天轮转、保留 30 天，记录 IP、用户、方法、URL、参数、返回条数、响应片段（前 200 字符）和耗时。
- 主库 `log_entity` 表：字段与 Java 版一致，可用 `YLC_LOG_TO_DB=0` 关闭写库。

密码、验证码、token 等敏感字段会脱敏为 `***`；日志目录可用 `YLC_LOG_DIR` 覆盖。

### 弹幕生成方案

`downloadBullet` / `downloadBulletFile` 通过 `scheme` 参数选择方案：

| 方案 | 参数值 | 说明 |
| --- | --- | --- |
| 旧方案(ass) | `old_ass` | 原 Java 版逻辑，保留原有配置项 |
| 新方案(ass) | `new_ass` | 移植自 `json_to_ass.py`，支持防重叠、SC 颜色、统计表 / 直方图等（**默认**） |
| 新方案(srt) | `new_srt` | 同一套弹幕数据生成 SRT 字幕 |

默认方案由 `config.BULLET_SCHEME` 决定，可用环境变量 `YLC_BULLET_SCHEME` 覆盖；前端弹框的方案下拉会临时覆盖默认值。新方案的配置项在弹框里按方案动态显示（每个配置项用 `data-schemes` 标注适用方案，切换方案时隐藏无关项），由 `utils/danmaku_converter.py` 把 SQLite 弹幕行适配成参考代码的数据格式，三种方案返回结构一致：`[日志, 文件名, 文件内容]`。

**弹框交互要点**（`static/pages/dialog/downloadBullet.js` + `static/pages/liveChat.html`）：

- **统计表 / 直方图**：不再用独立开关，改为在各自的位置下拉框里选「关闭」或具体方位；默认开启，统计表默认左下、直方图默认左上。后端按 `statTablePos` / `statHistogramPos` 是否为 `off` 判断是否渲染（传 `off` 时文件明显变小）。
- **字体**：字体名称改为下拉选择（宋体、仿宋、楷体、等线、黑体、微软雅黑等常见字体），对应 ASS 的 `fontName`。
- **数字项**：字体大小、行距、间距等数字输入框带浏览器原生上下微调按钮，各项按约 10% 设置了不同的 `step`。
- **偏好设置**：从「修改偏好设置」弹框下载成功后，配置写入浏览器 `localStorage`（key 为 `ytlc_bullet_preference`），下次打开弹框自动填充并提示「已记录偏好设置」。开始时间、延迟不写入偏好。首页「下载弹幕」下拉框的三个入口：使用默认配置 / 使用偏好设置 / 修改偏好设置。

### 用户统计页（static/pages/userStats.html）

- **活跃统计**：日期范围可手动输入或用「本周 / 本月 / 本季度 / 本年」快捷填充；按 `author_id` 分组统计发言次数，横向柱状图默认前 10，点「更多」依次为前 20 / 前 50。点击用户名或柱子弹出该用户按直播日期的竖向柱状图，点击柱子跳转到对应场次的 YouTube 直播。
- **个人画像**：用户名下拉默认展示本年度发言最多的前 10 人，输入关键字实时搜索；点击用户名时若存在重名，弹框列出所有候选 `author_id` 及历史用户名让用户确认。确认后左侧表格按时间倒序展示该 ID 的全部发言（点击日期跳转到对应时间点），右侧按发言内容生成词云。
- **跨年度聚合**：日期范围或个人画像查询会按年份拆分到对应 SQLite 文件，在内存里合并结果；`live_date` 使用 `[起点, 终点)` 字符串区间比较，可走日期索引。
- **词云分词**：不引入额外依赖，用「表情标记 + 英文单词 + 中文 2~4 字片段」统计，并过滤常见语气词与短词被长词覆盖的重复项。

---

## 6. 与原 Java 版的主要差异

| 项目 | Java 版 | Flask 版 |
| --- | --- | --- |
| 弹幕下载 | `Runtime.exec("python -m chat_downloader ...")` | `from chat_downloader import ChatDownloader` 直接调用 |
| 直播信息 | `curl` 抓 YouTube 网页并正则解析 | 官方 Data API v3（`YLC_YOUTUBE_API_KEY`） |
| 全文检索 | PostgreSQL GIN + `to_tsvector` | SQLite FTS5 trigram（可选，自动降级 LIKE） |
| 去重 | `NOT EXISTS (SELECT 1 ...)` | `UNIQUE(timestamp)` + `INSERT OR IGNORE` |
| 密码 | bcrypt | bcrypt（兼容原库哈希） |
| JWT | JJWT | PyJWT（**密钥相同也不互通，需重新登录**） |
| 字段映射 | MyBatis 自动驼峰转下划线 | 请求 `normalize_payload()`、响应 `CamelCaseJSONProvider` 双向转换 |

---

## 7. 数据迁移

完整方案见 [`docs/MIGRATION.md`](docs/MIGRATION.md)，包含表结构映射、千万级导入步骤、校验与灰度切换方案。

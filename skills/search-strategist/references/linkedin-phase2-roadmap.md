# LinkedIn 人搜阶段二开发路线图（2026-12-31）

> 备忘：记录阶段二待实现功能及技术方案评估

---

## 一、筛选器实现优先级

### P0 - 高优先级（影响核心使用体验）

| 筛选器 | 优先级 | 难度 | 状态 |
|:--|:--|:--|:--|
| **Years of Experience** | P0 | M | Sales Navigator 才有，免费版无 |
| **Seniority** | P0 | M | Sales Navigator 才有，免费版无 |
| **Function** | P0 | M | Sales Navigator 才有，免费版无 |
| **Past company** | P0 | L | 阶段一已实现 current company，past 需补充 |

### P1 - 中优先级（提升搜索精度）

| 筛选器 | 优先级 | 难度 | 状态 |
|:--|:--|:--|:--|
| **School** | P1 | L | 需 URN，需建立映射表 |
| **Industry** | P1 | M | 494 个行业，需 URN |
| **Profile language** | P1 | L | 中文/英文 |
| **Service categories** | P1 | L | Web设计/SEO/法律等 |

### P2 - 低优先级（锦上添花）

| 功能 | 优先级 | 说明 |
|:--|:--|:--|
| **Boolean 模式切换** | P2 | `--match natural` / `--match boolean` |
| **职位名称筛选** | P2 | `--job` 参数（对应「当前/过往职位」） |
| **公司规模** | P2 | Sales Navigator 独有 |
| **公司变化时间** | P2 | Sales Navigator 独有（90天内换工作等） |

---

## 二、技术方案评估

### 1. Years of Experience / Seniority / Function

**现状**：LinkedIn 免费版无直接年龄/经验筛选器，仅 Sales Navigator 有。

**实测发现**：
```javascript
// LinkedIn 页面 DOM 中存在这些字段（Sales Navigator 用）
seniorityV2: []
functionV2: []
```

**方案**：
1. **方案 A（推荐）**：通过 `--filter 'Experience=5-10年'` 间接实现
   - 将文本解析为关键词组合：`"5年经验 OR 6年经验 OR ..."`
   - 优点：无需修改 URL，兼容现有逻辑
   - 缺点：精度依赖关键词匹配

2. **方案 B**：实测 URL 参数是否支持
   - 尝试 `yearsMin=5&yearsMax=10` 或 `seniority=mid-senior`
   - 缺点：如果免费版不支持，方案失败

### 2. Past company

**现状**：阶段一已实现 `currentCompany` facet，缺失 `pastCompany`。

**方案**：
```python
# URL 已支持 pastCompany（通过实测验证）
# 添加 --past-company 参数即可
```

### 3. School / Industry / Service categories

**现状**：这些筛选器在 LinkedIn 中需要 URN（数字 ID）。

**方案**：
1. **方案 A（推荐）**：建立 URN 映射表
   - 首次搜索后从 URL 中提取 URN
   - 回填到 `config/hlinkedin.json`
   - 示例：`"school_urns": {"清华大学": "102454443"}`

2. **方案 B**：直接用关键词模糊匹配
   - 用户输入"清华大学"，自动补全为 URN
   - 缺点：可能匹配错误

### 4. Boolean 模式切换

**现状**：自然语言搜索不支持引号和 Boolean 运算符。

**方案**：
```bash
# 默认：自然语言模式
hlc l-search "合规 负责人"  # 返回同时包含"合规"和"负责人"的结果

# Boolean 模式
hlc l-search "合规 AND 负责人" --match boolean
hlc l-search '"合规负责人"' --match boolean  # 精确短语匹配
```

---

## 三、URN 映射表回填策略

### 城市 URN（geo_urns）
| 城市 | URN | 状态 |
|:--|:--|:--|
| 北京 | 102890883 | ✅ |
| 上海 | 102277141 | ✅ |
| 深圳 | 102277341 | ✅ |
| 广州 | 102277339 | 待补 |
| 成都 | 102277340 | 待补 |

### 公司 URN（company_urns）
| 公司 | URN | 状态 |
|:--|:--|:--|
| 腾讯 | 10581233 | ✅ |
| 字节 | 10393607 | ✅ |
| 阿里 | 10248777 | ✅ |
| 华为 | 10053643 | ✅ |

### 学校 URN（school_urns）- 首批
| 学校 | URN | 状态 |
|:--|:--|:--|
| 清华大学 | 102454443 | 待补 |
| 北京大学 | 102389253 | 待补 |
| 复旦大学 | 102454444 | 待补 |

---

## 四、风险评估

| 风险 | 概率 | 影响 | 缓解措施 |
|:--|:--|:--|:--|
| LinkedIn 改版 | 高 | 高 | 定期刷新能力表 |
| URN 变更 | 中 | 中 | 实时回填 + fallback 逻辑 |
| 免费版无高级筛选器 | 高 | 高 | 用关键词间接实现 |
| 节流风控 | 中 | 中 | 降低配额 + 随机间隔 |

---

## 五、验收标准

阶段二 MVP 完成标志（满足以下 3 项）：
1. ✅ `--city` 支持明文（自动查 URN）
2. ✅ `--past-company` 可用
3. ✅ `--school` / `--industry` 至少 1 个可用
4. ⏳ Boolean 模式（可选）

---

## 六、待验证项

| 项目 | 验证方式 |
|:--|:--|:--|
| `yearsMin` / `yearsMax` URL 参数 | 实测 |
| `seniority` URL 参数 | 实测 |
| `pastCompany` facet 语法 | 实测 |
| `schoolFreetext` facet 语法 | 实测 |

---

*文档维护：2026-12-31*
*下次更新：阶段二 MVP 完成后*

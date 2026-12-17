# 示例文档

查看 [官方主页](https://example.com) 或阅读 [本地指南](./guide.md#install)。

![架构图](assets/arch.png "Architecture")

```markdown
代码块里的假链接不应被提取：[fake](https://broken.invalid)
![fake-img](missing.png)
```

行内代码 `[inline-fake](nope.md)` 会被忽略，但 [Python](https://en.wikipedia.org/wiki/Python_(programming_language)) 会被保留。

忽略纯锚点 [跳到顶部](#示例文档) 与邮箱 [联系我](mailto:hi@example.com)。

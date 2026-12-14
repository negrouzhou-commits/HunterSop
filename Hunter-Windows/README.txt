Hunter Capture - 候选人抓取工具（Windows 安装说明）
==================================================

这是什么
  打开候选人简历网页，点一下浏览器图标，自动把页面整理成结构化的
  候选人档案（Markdown 文件），保存到本文件夹的 candidates 目录。


安装步骤
  1. 确保电脑装了 Python 3.10 或更高版本（没装的话，install.bat 会提示你去装）
  2. 双击 install.bat，按提示操作
  3. 中途会打开一个配置文件，把 ANTHROPIC_AUTH_TOKEN= 后面替换成你的 API key，
     保存并关闭记事本，安装会自动继续
  4. 安装完成后，安装 Chrome 插件：
       - 浏览器地址栏输入  chrome://extensions
       - 右上角打开「开发者模式」
       - 点「加载已解压的扩展程序」
       - 选择本文件夹里的  extension  文件夹
  5. 完成。以后开机自动运行，你不用再管服务。


日常使用
  - 打开任意候选人简历 / 职位页面
  - 点浏览器工具栏的「Hunter Capture」图标
  - 页面右上角弹出「已保存」即完成
  - 档案在 candidates 目录，文件名形如 2026-12-10_153000-张三-某公司.md


常见问题
  - 点图标没反应 / 红叉：确认加载插件时「开发者模式」是开的；页面刷新一次再点；
    不要停在 chrome:// 开头的页面上点。
  - 提示认证失败：检查 server\.env 里的 key 是否填对。
  - 想换 key：用记事本编辑 server\.env，改完保存，重启电脑或手动重新运行一次服务即可。


开机自启在哪
  启动文件夹里的 HunterCapture.bat：
  %APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\HunterCapture.bat


卸载
  1. 删除上面那个 HunterCapture.bat（停止开机自启）
  2. 在任务管理器里结束 pythonw.exe 进程（停止当前服务）
  3. 删除本文件夹即可

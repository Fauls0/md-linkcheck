"""支持 `python -m md_linkcheck.gui` 启动及 PyInstaller 打包入口。"""

from md_linkcheck.gui.app import main

if __name__ == "__main__":
    main()

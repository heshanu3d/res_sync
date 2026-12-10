# Client Python 环境

本程序不附带 Python。请在 Windows x64 安装 Python 3.10 或更新版本，并使用同一个 Python 环境安装依赖：

```powershell
python -m pip install -r requirements.txt
```

如果使用虚拟环境，请先激活它，再运行 `python ui/main.py client`。UI 在线更新只更新源代码和依赖说明，不会自动安装或修改 Python 包。

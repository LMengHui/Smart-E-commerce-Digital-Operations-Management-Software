$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$name = "企政通智能电商数字化运营管理软件"
$exe = Join-Path $root ("dist\" + $name + ".exe")

Push-Location $root
try {
    python -c "import PyInstaller, webview" 2>$null
    if ($LASTEXITCODE -ne 0) {
        python -m pip install -r requirements-build.txt
        if ($LASTEXITCODE -ne 0) {
            throw "无法安装打包工具，请检查 Python 与网络环境。"
        }
    }

    python -m PyInstaller `
        --noconfirm `
        --clean `
        --onefile `
        --windowed `
        --paths "$root\backend" `
        --additional-hooks-dir "$root\hooks" `
        --exclude-module webview.platforms.android `
        --exclude-module webview.platforms.cef `
        --exclude-module webview.platforms.cocoa `
        --exclude-module webview.platforms.gtk `
        --exclude-module webview.platforms.qt `
        --name $name `
        --add-data "$root\frontend;frontend" `
        --distpath "$root\dist" `
        --workpath "$root\build" `
        --specpath "$root\build" `
        "$root\run.py"

    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller 打包失败，退出代码：$LASTEXITCODE"
    }
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "打包命令结束，但未找到输出文件：$exe"
    }

    $file = Get-Item -LiteralPath $exe
    Write-Host "EXE 已生成：$($file.FullName)"
    Write-Host "文件大小：$([math]::Round($file.Length / 1MB, 1)) MB"
}
finally {
    Pop-Location
}

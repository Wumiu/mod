# Locate a working x64 runtime with the project's native inspection dependencies.
# Returns an executable path so all subprocesses use that exact interpreter.
function Get-CoopPython {
    # Keep native inspection dependencies inside this project, not in a global
    # Python installation. Child coordinator processes inherit the same path.
    $root = Split-Path -Parent $PSScriptRoot
    $moduleDir = Join-Path $root '_dev\python_modules'
    if (Test-Path -LiteralPath $moduleDir) {
        $env:PYTHONPATH = $moduleDir + [IO.Path]::PathSeparator + $env:PYTHONPATH
    }
    $probeScript = Join-Path $PSScriptRoot 'runtime_probe.py'
    # Prefer the self-contained portable Python shipped in the friend package so
    # no system Python install is required.
    $bundled = Join-Path $root 'python\python.exe'
    if (Test-Path -LiteralPath $bundled) {
        try {
            $result = @(& $bundled -B $probeScript 2>$null)
            if ($LASTEXITCODE -eq 0 -and $result.Count -eq 1 -and (Test-Path -LiteralPath $result[0])) {
                return $result[0]
            }
        } catch {}
    }
    $candidates = @(
        @{ Command = 'py'; Prefix = @('-3.14') },
        @{ Command = 'py'; Prefix = @('-3.13') },
        @{ Command = 'py'; Prefix = @('-3.12') },
        @{ Command = 'py'; Prefix = @('-3.11') },
        @{ Command = 'py'; Prefix = @('-3.10') },
        @{ Command = 'py'; Prefix = @('-3') },
        @{ Command = 'python'; Prefix = @() }
    )
    foreach ($candidate in $candidates) {
        if (-not (Get-Command $candidate.Command -ErrorAction SilentlyContinue)) { continue }
        try {
            $prefixArgs = $candidate.Prefix
            $result = @(& $candidate.Command @prefixArgs -B $probeScript 2>$null)
            if ($LASTEXITCODE -eq 0 -and $result.Count -eq 1 -and (Test-Path -LiteralPath $result[0])) {
                return $result[0]
            }
        } catch { continue }
    }
    throw '未找到已安装 numpy 与 frida 的 64 位 Python（支持 Python 3.10–3.14）；请运行 pip install -r requirements-friend.txt'
}

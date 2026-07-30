function Import-EnvFile([string]$Path) {
    if (-not (Test-Path $Path)) { return }
    Get-Content $Path | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $pair = $line.Split("=", 2)
            Set-Item -Path ("env:" + $pair[0].Trim()) -Value $pair[1]
        }
    }
}
Import-EnvFile 'D:\miniOrange_Projects\legal-ai-platform_fork_ankit\legal_ai_platform\.env'
Set-Location 'D:\miniOrange_Projects\legal-ai-platform_fork_ankit\legal_ai_platform'
& 'D:\miniOrange_Projects\legal-ai-platform_fork_ankit\.venv\Scripts\python.exe' -m uvicorn legal_ai_platform.gateway.app:app --host 0.0.0.0 --port 8080

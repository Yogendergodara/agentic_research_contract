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
Import-EnvFile 'D:\miniOrange_Projects\legal-ai-platform_fork_ankit\legal_ai_reasoning\.env'
Set-Location 'D:\miniOrange_Projects\legal-ai-platform_fork_ankit\legal_ai_reasoning'
& 'D:\miniOrange_Projects\legal-ai-platform_fork_ankit\.venv\Scripts\python.exe' -m uvicorn legal_ai_reasoning.main:app --host 0.0.0.0 --port 8004

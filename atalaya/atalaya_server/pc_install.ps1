# Installs atalaya-pc on this PC and pairs it with Atalaya (pc.py serves this file with its own
# address, a one-time code and the package's link filled in). Pasted into PowerShell as
#   irm http://homeassistant.local:8099/pc/install.ps1?code=123456 | iex
# it runs in that same window: no `exit`, which would close it.

& {
    $ErrorActionPreference = 'Stop'
    $server = '__SERVER__'
    $code = '__CODE__'
    $package = '__PACKAGE__'
    $task = 'Atalaya PC'

    Write-Host 'Atalaya: instalando el control del PC...' -ForegroundColor Cyan

    # 1. uv, which installs Python and the program, only for this user.
    $uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
    if (-not $uv) {
        Write-Host '  - Instalando uv (astral.sh)'
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
        $uv = Join-Path $env:USERPROFILE '.local\bin\uv.exe'
    }
    if (-not (Test-Path $uv)) { throw "No encuentro uv en $uv" }

    # 2. The program, from Atalaya itself (the same version it expects).
    $running = Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    if ($running) {
        # Not started again by itself while its files are replaced (step 4 leaves the task as it should be).
        Set-ScheduledTask -TaskName $task -Trigger (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME") `
            -ErrorAction SilentlyContinue | Out-Null
        Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    }
    Write-Host '  - Instalando atalaya-pc'
    & $uv tool install --force $package
    if ($LASTEXITCODE -ne 0) { throw 'uv no pudo instalar atalaya-pc' }
    $bin = Join-Path $env:USERPROFILE '.local\bin'
    $cli = Join-Path $bin 'atalaya-pc.exe'
    $quiet = Join-Path $bin 'atalaya-pcw.exe'

    # 3. Pair: the one-time code becomes this PC's own key.
    & $cli pair --server $server --code $code --name $env:COMPUTERNAME
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo emparejar: pide otro código en Atalaya' }

    # 4. Always on: a task at sign-in, in this session (a service could not see the windows),
    #    without a window, restarted every minute if it stops.
    $user = "$env:USERDOMAIN\$env:USERNAME"
    $action = New-ScheduledTaskAction -Execute $quiet -Argument 'run'
    $trigger = @(
        (New-ScheduledTaskTrigger -AtLogOn -User $user),
        (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1))
    )
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Description 'Lets Atalaya drive this PC on the TV' -Force | Out-Null
    Start-ScheduledTask -TaskName $task

    Write-Host ''
    Write-Host 'Listo: el PC ya aparece en Atalaya (Casa > PC).' -ForegroundColor Green
    Write-Host 'Abre YouTube y Twitch una vez en la ventana de Chrome que abra Atalaya para aceptar cookies o iniciar sesion.'
}

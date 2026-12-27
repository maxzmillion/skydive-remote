## Optional, local setup. Run under the same Windows account as Skydive Remote.
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Open a normal PowerShell window for setup.'
}
$name = 'Skydive Remote - Recovery'
$python = (Get-Item -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python311\pythonw.exe')).FullName
$scriptPath = (Get-Item -LiteralPath (Join-Path $PSScriptRoot 'supervisor.py')).FullName
$sid = $identity.User.Value
$service = New-Object -ComObject Schedule.Service
$service.Connect()
$folder = $service.GetFolder('\')
$task = $service.NewTask(0)
$task.RegistrationInfo.Description = 'Check Skydive Remote every minute during this user session. Restore a missing monitor only if the user previously started the host.'
$task.Principal.UserId = $sid
$task.Principal.LogonType = 3  # Interactive token, no password
$task.Principal.RunLevel = 0
$task.Settings.Enabled = $true
$task.Settings.MultipleInstances = 2  # Ignore new instances while supervising
$task.Settings.StartWhenAvailable = $true
$task.Settings.DisallowStartIfOnBatteries = $false
$task.Settings.StopIfGoingOnBatteries = $false
$task.Settings.WakeToRun = $false
$task.Settings.ExecutionTimeLimit = 'PT0S'
$trigger = $task.Triggers.Create(1)
$trigger.StartBoundary = (Get-Date).AddSeconds(12).ToString('yyyy-MM-ddTHH:mm:ss')
$trigger.Enabled = $true
$trigger.Repetition.Interval = 'PT1M'
$action = $task.Actions.Create(0)
$action.Path = $python
$action.Arguments = '-B "' + $scriptPath + '" --recover'
$action.WorkingDirectory = $PSScriptRoot
# Create only. Never overwrite or take over another task.
$registered = $folder.RegisterTaskDefinition($name, $task, 2, $sid, $null, 3)
$registered | Select-Object Name,Enabled,NextRunTime

# Run locally as administrator, as the same Windows user who enrolled the iPhone.
# Does not ask for or store a Windows Hello PIN or RustDesk password.
[CmdletBinding()]
param([ValidateSet('Prepare','Verify','Revoke')][string]$Mode='Prepare')
$ErrorActionPreference='Stop'
$group='Skydive Remote v13 RustDesk recovery'
$exe=Join-Path $env:ProgramFiles 'RustDesk\rustdesk.exe'
$stateDir=Join-Path $env:LOCALAPPDATA 'SkydiveRemote'
$marker=Join-Path $stateDir 'rustdesk-recovery.json'
if(-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){
 throw 'Run this script locally as Administrator. Do not disable UAC.'
}
if($Mode -eq 'Revoke'){
 if(Test-Path -LiteralPath $marker){Remove-Item -LiteralPath $marker}
 $service=Get-Service RustDesk -ErrorAction SilentlyContinue
 if($service){Stop-Service RustDesk -Force;Set-Service RustDesk -StartupType Disabled}
 Write-Host 'Recovery revoked; firewall restrictions retained. Also revoke the lost phone in Tailscale and rotate the separate RustDesk password.'
 return
}
$ts=Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
$status=& $ts status --json | ConvertFrom-Json
if($LASTEXITCODE -ne 0 -or $status.BackendState -ne 'Running'){throw 'Tailscale not running.'}
$key=Get-Content -LiteralPath (Join-Path $stateDir 'phone.json') -Raw | ConvertFrom-Json
$hostName= $status.Self.DNSName.TrimEnd('.')+':9443'
if($key.host -ne $hostName -or $key.login -ne $status.User.($status.Self.UserID).LoginName -or !$key.id){throw 'Current Tailscale account does not match the saved phone passkey.'}
$peers=@($status.Peer.PSObject.Properties.Value|Where-Object {$_.ID -eq $key.peer -and $_.OS -eq 'iOS' -and $_.UserID -eq $status.Self.UserID})
if($peers.Count -ne 1){throw 'Could not uniquely identify the enrolled iPhone. No changes made.'}
function Get-TailIPv4($IPs){
 $v=@($IPs|Where-Object {$_ -match '^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.\d{1,3}\.\d{1,3}$'})
 if($v.Count -ne 1){throw 'Expected exactly one Tailscale IPv4 address.'}
 return [net.ipaddress]::Parse($v[0]).ToString()
}
$phone=Get-TailIPv4 $peers[0].TailscaleIPs
$hostIP=Get-TailIPv4 $status.Self.TailscaleIPs
$adapter=@(Get-NetIPAddress -IPAddress $hostIP -AddressFamily IPv4)
if($adapter.Count -ne 1 -or $adapter[0].InterfaceAlias -notmatch 'Tailscale'){throw 'Could not identify the Tailscale adapter.'}
$alias=$adapter[0].InterfaceAlias
if($phone -eq $hostIP){throw 'Invalid phone address.'}
if(@(Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object {$_.Enabled -ne 'True' -or $_.DefaultInboundAction -eq 'Allow'}).Count){throw 'Firewall profiles must be enabled with default inbound block. No changes made.'}
# Windows rejects unspecified, loopback and multicast IPv6 range endpoints.
# Exclude ::, ::1 and ff00::/8: none is a remote unicast TCP peer.
# IPv4 broadcast is likewise not a remote unicast peer. Disable discovery in RustDesk.
$octets=[net.ipaddress]::Parse($phone).GetAddressBytes()
[uint64]$v=0
foreach($o in $octets){$v=($v -shl 8) -bor [uint64]$o}
function Format-IPv4([uint64]$n){
 return ('{0}.{1}.{2}.{3}' -f (($n -shr 24)-band 255),(($n -shr 16)-band 255),(($n -shr 8)-band 255),($n-band 255))
}
$other=@("0.0.0.1-$(Format-IPv4 ($v-1))","$(Format-IPv4 ($v+1))-255.255.255.254",'::2-feff:ffff:ffff:ffff:ffff:ffff:ffff:ffff')
$names=@('SkydiveV13-RustDesk-Block-In','SkydiveV13-RustDesk-Block-Out','SkydiveV13-RustDesk-Allow-Phone')
function Assert-RecoveryBlocks {
 foreach($i in 0..1){
  $n=$names[$i]
  $r=Get-NetFirewallRule -PolicyStore ActiveStore -Name $n -ErrorAction Stop
  $direction=@('Inbound','Outbound')[$i]
  if($r.Enabled -ne 'True' -or $r.Group -ne $group -or $r.Action -ne 'Block' -or $r.Direction -ne $direction -or $r.Profile -ne 'Any' -or ($r|Get-NetFirewallApplicationFilter).Program -ne $exe){throw "Incorrect active block rule: $n"}
  $actual=@(($r|Get-NetFirewallAddressFilter).RemoteAddress)
  if(@(Compare-Object ($other|Sort-Object) ($actual|Sort-Object)).Count){throw "Block address list does not match current enrolled phone: $n"}
 }
}
if($Mode -eq 'Prepare'){
 if(Get-Service RustDesk -ErrorAction SilentlyContinue){throw 'RustDesk is already installed. Do not run this first-install path; review existing services and rules first.'}
 if(Test-Path -LiteralPath $exe){throw 'RustDesk executable is already present; review before preparing.'}
 if(Test-Path -LiteralPath $marker){throw 'Existing recovery marker found; revoke/review before setup.'}
 # Retry safely after an interrupted first preparation. Do not touch any other rules.
 $existing=@(Get-NetFirewallRule -Group $group -ErrorAction SilentlyContinue)
 foreach($r in $existing){if($r.Name -notin $names -or ($r|Get-NetFirewallApplicationFilter).Program -ne $exe){throw 'Unexpected existing firewall rule; review manually.'}}
 foreach($r in ($existing|Sort-Object @{Expression={if($_.Action -eq 'Allow'){0}else{1}}})){Remove-NetFirewallRule -InputObject $r -ErrorAction Stop}
 # Block rules take precedence over vendor-created broad allow rules.
 try{
  New-NetFirewallRule -Name $names[0] -DisplayName 'Skydive RustDesk deny all other peers (in)' -Group $group -Direction Inbound -Action Block -Program $exe -RemoteAddress $other -Profile Any -ErrorAction Stop | Out-Null
  New-NetFirewallRule -Name $names[1] -DisplayName 'Skydive RustDesk deny all other peers (out)' -Group $group -Direction Outbound -Action Block -Program $exe -RemoteAddress $other -Profile Any -ErrorAction Stop | Out-Null
  Assert-RecoveryBlocks
  New-NetFirewallRule -Name $names[2] -DisplayName 'Skydive RustDesk approved iPhone (Tailscale)' -Group $group -Direction Inbound -Action Allow -Program $exe -Protocol TCP -LocalPort 21118 -LocalAddress $hostIP -RemoteAddress $phone -InterfaceAlias $alias -Profile Any -ErrorAction Stop | Out-Null
  $prepared=Get-NetFirewallRule -PolicyStore ActiveStore -Name $names[2] -ErrorAction Stop
  if($prepared.Action -ne 'Allow' -or $prepared.Enabled -ne 'True' -or $prepared.Direction -ne 'Inbound'){throw 'Approved-phone allow rule is not active.'}
 }catch{
  Get-NetFirewallRule -Name $names[2] -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction Stop
  throw "Firewall preparation failed. DO NOT install RustDesk. $($_.Exception.Message)"
 }
 Write-Host 'Phone-only firewall rules prepared BEFORE installation. Install RustDesk in its default C:\Program Files\RustDesk directory only.'
 Write-Host "Windows RustDesk whitelist (exact iPhone): $phone"
 Write-Host "iPhone RustDesk direct address: ${hostIP}:21118"
 Write-Host 'Do not use public ID or relay. Set ID and Relay servers to loopback; disable discovery, file transfer, clipboard and other unnecessary permissions; choose a separate high-entropy password locally.'
 Write-Host 'Run Verify after configuring RustDesk, with local recovery available. No recovery address has been published.'
 return
}
# Verify that the active rules still match the exact approved phone and host.
foreach($n in $names){
 $r=Get-NetFirewallRule -PolicyStore ActiveStore -Name $n
 if($r.Enabled -ne 'True' -or $r.Group -ne $group){throw "Missing active firewall rule: $n"}
 if((($r|Get-NetFirewallApplicationFilter).Program) -ne $exe){throw "Unexpected firewall executable: $n"}
}
Assert-RecoveryBlocks
$allow=Get-NetFirewallRule -PolicyStore ActiveStore -Name $names[2]
$af=$allow|Get-NetFirewallAddressFilter
$pf=$allow|Get-NetFirewallPortFilter
$if=$allow|Get-NetFirewallInterfaceFilter
if($allow.Action -ne 'Allow' -or $af.RemoteAddress -ne $phone -or $af.LocalAddress -ne $hostIP -or $pf.LocalPort -ne '21118' -or $if.InterfaceAlias -ne $alias){throw 'Approved-phone allow rule does not match.'}
# Disable only other explicitly RustDesk executable inbound allow rules,
# not unrelated software rules. Operator reviews the list before applying.
$extra=@(Get-NetFirewallRule -PolicyStore ActiveStore -Direction Inbound -Action Allow -Enabled True | Where-Object {$_.Name -ne $names[2]} | Where-Object {
 $a=$_|Get-NetFirewallApplicationFilter
 [Environment]::ExpandEnvironmentVariables($a.Program) -eq $exe
})
if($extra.Count){
 $extra|Select-Object Name,DisplayName|Format-Table
 if((Read-Host 'Disable these additional RustDesk-only inbound allow rules? Type DISABLE') -ne 'DISABLE'){throw 'No recovery published.'}
 foreach($r in $extra){Disable-NetFirewallRule -Name $r.Name}
}
$service=Get-CimInstance Win32_Service -Filter "Name='RustDesk'"
if(!$service -or $service.State -ne 'Running' -or $service.StartMode -ne 'Auto' -or $service.PathName -notlike "*$exe*"){throw 'RustDesk must be running as an automatic service from the expected installation path.'}
$listener=@(Get-NetTCPConnection -State Listen -LocalPort 21118 -ErrorAction SilentlyContinue)
if(!$listener.Count){throw 'No RustDesk direct-IP listener is present.'}
foreach($l in $listener){if((Get-Process -Id $l.OwningProcess).Path -ne $exe){throw 'Unexpected process on direct-IP port.'}}
Write-Host "iPhone direct IP connection: ${hostIP}:21118"
Write-Host 'Before publishing: test cellular Tailscale access, non-Tailscale LAN denial, public ID/relay denial, correct Windows Hello PIN entry, display sleep, and reboot with local recovery. Verify that Tailscale Run Unattended is enabled. Do not store the Windows PIN.'
if((Read-Host 'After ALL tests pass, type VERIFIED. Otherwise press Enter to stop') -ne 'VERIFIED'){throw 'No recovery published.'}
@{verified=$true;peer=$key.peer;credentialId=$key.id;host=$key.host;phone=$phone;address=$hostIP;port=21118}|ConvertTo-Json -Compress|Set-Content -LiteralPath $marker -Encoding ascii
Write-Host 'Recovery address published to the enrolled iPhone only. No Windows or RustDesk password was recorded.'

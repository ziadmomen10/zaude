# console_reaper.ps1 - keeps a Windows workstation that runs many agent shells from running out of memory.
# Long agent sessions can leak hundreds of console host processes; when free memory runs out, the terminal
# (and the session in it) dies. This kills ONLY console hosts (OpenConsole.exe / conhost.exe) whose parent
# process no longer exists, i.e. hosts with no owner. Default is a dry run. Use -Kill to act.
#   powershell -NoProfile -File console_reaper.ps1                 (report)
#   powershell -NoProfile -File console_reaper.ps1 -Kill           (report + kill orphans)
#   powershell -NoProfile -File console_reaper.ps1 -LowGB 3        (warn threshold, default 2 GB)
# Prints one summary line. WARN=LOW_MEMORY = launch no new agent or local build this tick.
param([switch]$Kill, [double]$LowGB = 2)
$ErrorActionPreference = 'SilentlyContinue'
$procs = Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name,WorkingSetSize
$alive = @{}
foreach ($p in $procs) { $alive[[int]$p.ProcessId] = $true }
$hosts = $procs | Where-Object { $_.Name -in @('OpenConsole.exe','conhost.exe') }
$orphans = $hosts | Where-Object { -not $alive.ContainsKey([int]$_.ParentProcessId) }
$orphanMB = [int](($orphans | Measure-Object WorkingSetSize -Sum).Sum / 1MB)
$killed = 0
if ($Kill) {
  foreach ($o in $orphans) {
    try { Stop-Process -Id ([int]$o.ProcessId) -Force -ErrorAction Stop; $killed++ } catch {}
  }
}
$os = Get-CimInstance Win32_OperatingSystem
$freeGB = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
"PC_MEM free_gb=$freeGB console_hosts=$($hosts.Count) orphans=$($orphans.Count) orphan_mb=$orphanMB killed=$killed" +
  $(if ($freeGB -lt $LowGB) { ' WARN=LOW_MEMORY' } else { '' })

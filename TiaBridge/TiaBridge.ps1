# TiaBridge.ps1 - MCP server over stdio giving an agent, of any MCP client, access to the offline TIA Portal V20 project.
# First setup adds it to the clients it is told (tools\setup\setup.ps1 --client).
# Agent guides: docs\agent\. Settings: TiaBridge\settings.json (optional, gitignored).
param(
    [string]$ToolScript = '',   # tests: extra tool registrations dot-sourced after the bridge tools
    [switch]$NoTools,           # tests: register no bridge tools
    [string]$SettingsPath = "", # default: settings.json next to this script
    # who drives the bridge, which decides its tools (Bridge.ps1, $script:ClientModeTools): mcp, an agent (the default);
    # report-run, a report run of the TIA dashboard (TiaAgentStatus\reportrun.py); vc-ui, a version-control job, which a
    # program starts without an agent (TiaAgentStatus\vcjob.py)
    [ValidateSet('mcp', 'report-run', 'vc-ui')][string]$ClientMode = '',
    [switch]$ReportRun          # the same as -ClientMode report-run
)
$ErrorActionPreference = 'Stop'

# Openness keeps TIA's call-backs for a session attached from an STA thread in a queue that only that thread's own calls empty,
# and TIA's UI thread waits for each one: a change TIA made to something a disposed or idle session had read hung TIA
# (docs\agent\openness-failures.md). From an MTA thread a call-back runs at once. Started -STA, as first setup registers it, the
# script runs again, whole, on an MTA thread of its own; a window it shows gets an STA thread of its own (Invoke-OnStaThread).
if ([Threading.Thread]::CurrentThread.GetApartmentState() -eq 'STA') {
    $rs = [runspacefactory]::CreateRunspace($Host)
    $rs.ApartmentState = 'MTA'; $rs.ThreadOptions = 'ReuseThread'; $rs.Open()
    $ps = [powershell]::Create(); $ps.Runspace = $rs
    $null = $ps.AddCommand($PSCommandPath)
    foreach ($k in $PSBoundParameters.Keys) { $null = $ps.AddParameter($k, $PSBoundParameters[$k]) }
    try { $null = $ps.Invoke() }
    catch { [Console]::Error.WriteLine("TiaBridge stopped: $($_.Exception.Message)"); exit 1 }
    foreach ($e in $ps.Streams.Error) { [Console]::Error.WriteLine("TiaBridge: $e") }
    exit
}

foreach ($f in 'Guides.ps1', 'Mcp.ps1', 'Tia.ps1', 'Repo.ps1', 'Rules.ps1', 'Guards.ps1', 'Bridge.ps1', 'Results.ps1', 'State.ps1',
               'Tools\Objects.ps1', 'Tools\Plc.ps1', 'Tools\Hmi.ps1', 'Tools\Library.ps1', 'Tools\LibraryChange.ps1',
               'Tools\Session.ps1', 'Tools\Probe.ps1', 'Tools\Report.ps1', 'Tools\CrossReference.ps1', 'Tools\Background.ps1', 'Tools\Safety.ps1',
               'Tools\FullExport.ps1', 'Tools\Settings.ps1') {
    . (Join-Path $PSScriptRoot $f)
}

if (-not $SettingsPath) { $SettingsPath = Join-Path $PSScriptRoot "settings.json" }
Initialize-BridgeContext (Get-BridgeSettings $SettingsPath)
$script:Bridge.clientMode = Resolve-BridgeClientMode $ClientMode -ReportRun:$ReportRun
Start-BridgeState $script:Bridge.settings.projectsRoot   # State.ps1: the state file for observers
$script:McpToolDispatch = { param($Name, $Handler, $Arguments) Invoke-BridgeTool $Name $Handler $Arguments }
$script:McpInstructions = Get-BridgeInstructions

if (-not $NoTools) {
    Register-SessionTools
    Register-ObjectTools
    Register-LibraryTools
    Register-LibraryChangeTools
    Register-ProbeTool
    Register-ReportTool
    Register-CrossReferenceTool
    Register-BackgroundTools
    Register-SafetyTool
    Register-FullExportTool
}
if ($ToolScript) { . $ToolScript }
Start-McpLoop
try { $null = Stop-CrossReference } catch { Write-BridgeLog "Cross-reference python not closed: $($_.Exception.Message)" }
try { Stop-BackgroundOnExit } catch { Write-BridgeLog "Background session not closed: $($_.Exception.Message)" }
Stop-BridgeState

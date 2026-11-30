$here = Split-Path -Parent $MyInvocation.MyCommand.Path
foreach ($f in 'Mcp.ps1', 'Tia.ps1', 'Repo.ps1', 'Rules.ps1', 'Guards.ps1', 'Bridge.ps1', 'Results.ps1', 'State.ps1', 'Tools\Objects.ps1', 'Tools\Library.ps1', 'Tools\Session.ps1') { . (Join-Path $here "..\$f") }
if (-not ('Siemens.Engineering.ProjectArchivationMode' -as [type])) {
    Add-Type -TypeDefinition 'namespace Siemens.Engineering { public enum ProjectArchivationMode { None, Compressed, DiscardRestorableData, DiscardRestorableDataAndCompressed } }'
}

# The message of what Block throws, $null when it throws nothing.
function Get-ThrownText([scriptblock]$Block) { try { $null = & $Block } catch { return $_.Exception.Message }; $null }

# The bridges that programs of this repo start (TiaBridge.ps1 -ClientMode): a report run of the TIA dashboard
# (report-run, or -ReportRun; TiaAgentStatus\reportrun.py) reads the project and makes its change report; a
# version-control job (vc-ui; TiaAgentStatus\vcjob.py) exports, reports and archives. Each keeps out of the way of an
# agent's bridge on the same TIA.

Describe 'the client mode of TiaBridge.ps1''s parameters' {
    It 'is mcp without one, the mode given, and report-run for -ReportRun' {
        Resolve-BridgeClientMode '' | Should Be 'mcp'
        Resolve-BridgeClientMode 'vc-ui' | Should Be 'vc-ui'
        Resolve-BridgeClientMode '' -ReportRun | Should Be 'report-run'
        Resolve-BridgeClientMode 'report-run' -ReportRun | Should Be 'report-run'
    }

    It 'refuses -ReportRun with another mode' {
        { Resolve-BridgeClientMode 'vc-ui' -ReportRun } | Should Throw '-ReportRun is -ClientMode report-run, not vc-ui.'
    }

    It 'takes no other mode' {
        $script = [System.IO.File]::ReadAllText((Join-Path $here '..\TiaBridge.ps1'))
        $script | Should Match ([regex]::Escape("[ValidateSet('mcp', 'report-run', 'vc-ui')][string]`$ClientMode"))
        @($script:ClientModeTools.Keys | Sort-Object) -join ',' | Should Be 'report-run,vc-ui'
    }
}

Describe 'a report-run bridge' {
    $root = Join-Path $TestDrive 'projects'

    It 'refuses every tool but tia_status, connect, full_export and change_report, before the tool runs' {
        Initialize-BridgeContext @{ projectsRoot = $root; maxResponseChars = 20000 }
        $script:Bridge.clientMode = Resolve-BridgeClientMode '' -ReportRun
        $script:ran = 0
        foreach ($name in 'import', 'save', 'archive', 'project_open', 'compile', 'list', 'export') {
            $d = Invoke-BridgeTool $name { param($a) $script:ran++; @{ ok = $true } } (New-Object psobject)
            $d.result.ok | Should Be $false
            $d.result.refused | Should Be "$name is refused in a report run of the TIA dashboard: it runs tia_status, connect, full_export, change_report only."
        }
        $script:ran | Should Be 0
        foreach ($name in 'tia_status', 'connect', 'full_export', 'change_report') {
            (Invoke-BridgeTool $name { param($a) @{ ok = $true } } (New-Object psobject)).result.ok | Should Be $true
        }
    }

    It 'says in its state file that it is a report run, so the dashboard names it so' {
        Initialize-BridgeContext @{ projectsRoot = $root; maxResponseChars = 20000 }
        $script:BridgeState = @{ started = (Get-BridgeStateTime); project = $null; pendingTia = 0 }
        try {
            (Get-BridgeStateDocument).client | Should Be 'mcp'
            $script:Bridge.clientMode = 'report-run'
            (Get-BridgeStateDocument).client | Should Be 'report-run'
        }
        finally { $script:BridgeState = $null }
    }

    It 'leaves an agent''s bridge its tools' {
        Initialize-BridgeContext @{ projectsRoot = $root; maxResponseChars = 20000 }
        (Invoke-BridgeTool 'compile' { param($a) @{ ok = $true } } (New-Object psobject)).result.ok | Should Be $true
    }
}

Describe 'a vc-ui bridge' {
    $root = Join-Path $TestDrive 'projects'

    It 'runs tia_status, connect, list, full_export, export, change_report and archive' {
        Initialize-BridgeContext @{ projectsRoot = $root; maxResponseChars = 20000 }
        $script:Bridge.clientMode = 'vc-ui'
        foreach ($name in $script:VcUiTools) {
            (Invoke-BridgeTool $name { param($a) @{ ok = $true } } (New-Object psobject)).result.ok | Should Be $true
        }
        @($script:VcUiTools) -join ',' | Should Be 'tia_status,connect,list,full_export,export,change_report,archive'
    }

    It 'refuses every write tool and every other tool, before the tool runs, and names the tools it runs' {
        Initialize-BridgeContext @{ projectsRoot = $root; maxResponseChars = 20000 }
        $script:Bridge.clientMode = 'vc-ui'
        $script:ran = 0
        $others = @($script:WriteTools + $script:ReadTools | Where-Object { $script:VcUiTools -notcontains $_ })
        $others.Count | Should BeGreaterThan $script:WriteTools.Count
        foreach ($name in $others + 'a_tool_added_later') {
            $d = Invoke-BridgeTool $name { param($a) $script:ran++; @{ ok = $true } } (New-Object psobject)
            $d.result.ok | Should Be $false
            $d.result.refused | Should Be ("$name is refused in the mode for version-control jobs without an agent (TiaBridge.ps1 " +
                                           '-ClientMode vc-ui): it runs tia_status, connect, list, full_export, export, change_report, archive only.')
        }
        $script:ran | Should Be 0
    }

    It 'says in its state file that it is the bridge of a version-control job' {
        Initialize-BridgeContext @{ projectsRoot = $root; maxResponseChars = 20000 }
        $script:Bridge.clientMode = 'vc-ui'
        $script:BridgeState = @{ started = (Get-BridgeStateTime); project = $null; pendingTia = 0 }
        try { (Get-BridgeStateDocument).client | Should Be 'vc-ui' }
        finally { $script:BridgeState = $null }
    }
}

Describe 'connect beside a report run or a version-control job' {
    $root = Join-Path $TestDrive 'Projects'
    $runs = Join-Path $root '_bridge\report-runs'

    # Openness stand-ins, as in Session.Tests.ps1: one TIA, process 1, with the project zzLine open
    function Set-FakeTia([string]$Mode = 'mcp') {
        Initialize-BridgeContext @{ projectsRoot = $root; archivesKept = 10; maxResponseChars = 20000 }
        $script:Bridge.clientMode = $Mode
        $p = New-Object psobject -Property @{ Name = 'zzLine'; Path = [System.IO.FileInfo]'C:\P\zzLine\zzLine.ap20'; IsModified = $false }
        $p | Add-Member ScriptMethod Archive { param($Dir, $Name, $Mode) $script:archived++; Set-Content (Join-Path $Dir.FullName $Name) 'zap' }
        $script:fakeTiaProject = $p
        $script:attached = 0; $script:archived = 0; $script:others = @()
    }
    function Import-Openness { }
    function Test-OpennessGroup { $null }
    function Get-TiaProcesses { @{ processId = 1; name = 'zzLine'; path = 'C:\P\zzLine\zzLine.ap20' } }
    function Connect-Tia { $script:attached++; $script:Bridge.project = $script:fakeTiaProject; $script:Bridge.processId = 1 }
    function Reset-TiaConnection { }
    function Get-TiaProject { $script:fakeTiaProject }
    function Get-TiaSoftwareList { @() }
    function Get-TiaAttachedPrograms([int]$ProcessId) { $script:others }

    # the record a report run or a job keeps while it runs (TiaAgentStatus\reportrun.py)
    function Write-RunRecord([string]$Folder, [hashtable]$More = @{}) {
        New-Item -ItemType Directory -Force -Path $runs | Out-Null
        $r = [ordered]@{ v = 1; pid = $PID; started = (Get-Date).ToString('yyyy-MM-ddTHH:mm:ss.fffzzz'); project = 'zzLine'
                         repo = (Join-Path $root $Folder); tia = $null; step = 'connect'; ended = $null }
        foreach ($k in $More.Keys) { $r[$k] = $More[$k] }
        Set-Content -LiteralPath (Join-Path $runs "$Folder.json") (ConvertTo-Json $r) -Encoding UTF8
    }
    function Clear-RunRecords { Remove-Item -LiteralPath $runs -Recurse -Force -ErrorAction SilentlyContinue }

    It 'makes no session archive in a report run or a job: it writes nothing to TIA, and an archive is no part of the job' {
        foreach ($mode in 'report-run', 'vc-ui') {
            Set-FakeTia $mode
            $r = Invoke-ConnectTool ('{}' | ConvertFrom-Json)
            $r.ok | Should Be $true
            $script:archived | Should Be 0
            $r.Contains('archive') | Should Be $false
            @(Get-ChildItem (Join-Path $root 'zzLine\archives') -ErrorAction SilentlyContinue).Count | Should Be 0
        }
    }

    It 'in a version-control job, archive makes the archive asked for, in archives\ of the repo' {
        Set-FakeTia 'vc-ui'
        $null = Invoke-ConnectTool ('{}' | ConvertFrom-Json)
        $d = Invoke-BridgeTool 'archive' { param($a) Invoke-ArchiveTool $a } ('{"reason": "before the release"}' | ConvertFrom-Json)
        try {
            $d.result.ok | Should Be $true
            # the reason as far as TIA's limit leaves it after the folder, which is as long as the temp folder is
            # (Session.Tests.ps1 holds the cut)
            $d.result.file -match '^archives\\tia-co-op-zzLine-(\d{4}-\d\d-\d\d_\d{6})[-.]' | Should Be $true
            $at = [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd_HHmmss', $null)
            $archives = Join-Path $root 'zzLine\archives'
            $name = ConvertTo-ArchiveName -Project 'zzLine' -Reason 'before the release' -At $at -Dir $archives
            $d.result.file | Should Be "archives\$name"
            $script:archived | Should Be 1
            @(Get-ChildItem $archives).Count | Should Be 1
        }
        finally { Remove-Item -LiteralPath (Join-Path $root 'zzLine\archives') -Recurse -Force -ErrorAction SilentlyContinue }
    }

    It 'in a version-control job, archive of a project with unsaved edits says to save it in TIA and try again, whatever the session record' {
        Set-FakeTia 'vc-ui'
        $null = Invoke-ConnectTool ('{}' | ConvertFrom-Json)
        $script:fakeTiaProject.IsModified = $true
        foreach ($unreadable in $null, 'The session record cannot be read.') {
            (Get-BridgeSession).unreadable = $unreadable
            $d = Invoke-BridgeTool 'archive' { param($a) Invoke-ArchiveTool $a } ('{"reason": "vc-job"}' | ConvertFrom-Json)
            $d.result.ok | Should Be $false
            $d.result.error.message | Should Be 'The project has unsaved changes, and TIA archives only a saved project. Save the project in TIA, then try again.'
        }
        $script:archived | Should Be 0
    }

    It 'of an agent, archive of a project with unsaved edits keeps the words for an agent' {
        Set-FakeTia
        $null = Invoke-ConnectTool ('{}' | ConvertFrom-Json)
        $script:fakeTiaProject.IsModified = $true
        Get-ThrownText { Invoke-ProjectArchive 'before' } | Should Be ('The project has unsaved changes, and TIA archives only a saved project. ' +
                                                                       "Use save (it also stores the user's own edits), then archive, or ask the user to save in TIA.")
        $script:archived | Should Be 1     # the session archive of connect
    }

    It 'in a report run or a job, refuses a TIA another program is attached to, before it attaches' {
        foreach ($mode in 'report-run', 'vc-ui') {
            Set-FakeTia $mode
            $script:others = @(@{ pid = 4242; path = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' })
            $r = Invoke-ConnectTool ('{}' | ConvertFrom-Json)
            $r.ok | Should Be $false
            $r.refused | Should Match '^Not now: a program is connected to this TIA'
            $r.refused | Should Match 'process 4242'
            $script:attached | Should Be 0
        }
    }

    It 'of an agent, refuses the repo of a report run that runs, before it attaches, and says when it can' {
        Clear-RunRecords
        Set-FakeTia
        Write-RunRecord 'zzLine'
        try { $r = Invoke-ConnectTool ('{}' | ConvertFrom-Json) } finally { Clear-RunRecords }
        $r.ok | Should Be $false
        $r.refused | Should Match 'The TIA dashboard is making a change report of zzLine'
        $r.refused | Should Match 'connect after it ends'
        $r.refused | Should Match 'on this TIA, since \d\d:\d\d: connect after it ends'
        $script:attached | Should Be 0
    }

    It 'of an agent, refuses the TIA of a report run that runs, whatever the repo' {
        Clear-RunRecords
        Set-FakeTia
        Write-RunRecord 'zzOther' @{ tia = 1; job = 'report-run' }
        try { $r = Invoke-ConnectTool ('{}' | ConvertFrom-Json) } finally { Clear-RunRecords }
        $r.ok | Should Be $false
        $r.refused | Should Match 'The TIA dashboard is making a change report'
        $script:attached | Should Be 0
    }

    It 'of an agent, refuses the repo and the TIA of a job that runs, naming the job and who runs it as its record says' {
        $cases = @(
            @{ more = @{ job = 'full-export'; caller = 'VS Code' }; who = 'VS Code' }
            @{ more = @{ job = 'archive'; tia = 1; repo = (Join-Path $root 'zzOther'); caller = 'Line tool' }; who = 'Line tool' }
            @{ more = @{ job = 'archive' }; who = 'vc-job' }      # a job whose caller gave no name
        )
        foreach ($c in $cases) {
            Clear-RunRecords
            Set-FakeTia
            Write-RunRecord 'zzLine' $c.more
            try { $r = Invoke-ConnectTool ('{}' | ConvertFrom-Json) } finally { Clear-RunRecords }
            $r.ok | Should Be $false
            $r.refused | Should Match ("^$([regex]::Escape($c.who)) runs the job $($c.more.job) of zzLine on this TIA, since \d\d:\d\d: " +
                                       'connect after it ends\. Two programs on one TIA have hung it\.$')
            $script:attached | Should Be 0
        }
    }

    It 'of an agent, refuses while the bridge of a run whose own process is gone still runs: it is on that TIA' {
        Clear-RunRecords
        Set-FakeTia
        $before = (Get-Process -Id $PID).StartTime.AddMinutes(-1).ToString('yyyy-MM-ddTHH:mm:ss.fffzzz')
        Write-RunRecord 'zzLine' @{ pid = 999999; bridge = $PID; started = $before }
        try { $r = Invoke-ConnectTool ('{}' | ConvertFrom-Json) } finally { Clear-RunRecords }
        $r.refused | Should Match 'The TIA dashboard is making a change report of zzLine'
        $script:attached | Should Be 0
    }

    It 'of an agent, connects beside a run that ended, a run whose process is gone, and a run on another TIA and repo' {
        Clear-RunRecords
        Write-RunRecord 'zzLine' @{ ended = (Get-Date).ToString('o'); job = 'full-export' }
        Write-RunRecord 'zzGone' @{ pid = 999999; tia = 1 }
        Write-RunRecord 'zzOther' @{ tia = 2; job = 'selective-export' }
        Set-FakeTia
        try { $r = Invoke-ConnectTool ('{}' | ConvertFrom-Json) } finally { Clear-RunRecords }
        $r.refused | Should BeNullOrEmpty
        $r.ok | Should Be $true
        $script:attached | Should Be 1
        $script:archived | Should Be 1
    }

    It 'of an agent, says in its state file which TIA it is about to attach to before it looks for a run, a TIA with a window' {
        Clear-RunRecords
        Set-FakeTia
        $script:BridgeState = @{ path = (Join-Path $TestDrive 'state.json'); started = (Get-BridgeStateTime); claude = $null; session = $null; herdr = $null
                                 project = $null; boundSince = $null; operation = $null; lastOperation = $null; lastPrompt = $null; pendingTia = 0; written = [DateTime]::MinValue }
        function Get-ProgramRunRefusal { $script:seen = (Get-Content -LiteralPath $script:BridgeState.path -Raw | ConvertFrom-Json).tia; 'stop here' }
        try { $null = Invoke-BridgeTool 'connect' { param($a) Invoke-ConnectTool $a } ('{}' | ConvertFrom-Json) }
        finally { $script:BridgeState = $null }
        $script:seen.pid | Should Be 1
        # the user's TIA: read as one without a window, the dashboard and herdr would tell the user to end it
        $script:seen.window | Should Be $true
    }
}

Describe 'what a refusal says to do next, by who reads it' {
    $agent = @{ mcp = $true; 'report-run' = $false; 'vc-ui' = $false }
    function Import-Openness { }
    function Get-TiaProcesses { }
    function Get-GlobalLibraryList { }

    # The texts a call of a report run or a job can return that hold an agent's next step: name -> text
    function Get-NextStepTexts {
        [ordered]@{
            'connect, no project open' = Get-ThrownText { Select-TiaProject @() '' }
            'connect, the project closed during the access dialog' = Get-ThrownText {
                $portal = [pscustomobject]@{ Projects = @() }
                $portal | Add-Member ScriptMethod Dispose { }
                Find-PortalProject $portal 'C:\P\zzLine.ap20' }
            'a call after connect, the project closed' = Get-ThrownText {
                $script:Bridge.projectName = 'zzLine'; $script:Bridge.projectPath = 'C:\P\zzLine.ap20'
                Get-TiaProject }
            'connect, the repo records another path' = Get-RepoOwnerRefusal 'C:\Projects\zzLine' 'C:\Old\zzLine.ap20' 'C:\P\zzLine.ap20'
            'export of a kind that does not export' = (Invoke-ExportTool ('{"kind": "master_copy", "names": ["*"]}' | ConvertFrom-Json)).refused
        }
    }

    It 'is the agent''s tool calls for an agent, and what the person does for a report run or a job' {
        # name -> the agent's text, the person's
        $want = @{
            'connect, no project open' = @(
                'No TIA Portal with an open project. If the user named a project to work on: project_open with its .ap20 path, then connect. Otherwise ask the user which project, or to open it in TIA.'
                'No TIA Portal with an open project. Open the project in TIA, then try again.')
            'connect, the project closed during the access dialog' = @(
                'The TIA process does not have the project C:\P\zzLine.ap20 open any more. Ask the user to open it, then call connect.'
                'The TIA process does not have the project C:\P\zzLine.ap20 open any more. Open it in TIA, then try again.')
            'a call after connect, the project closed' = @(
                'Project C:\P\zzLine.ap20 is not open in TIA any more. Ask the user to open it, then call connect.'
                'Project C:\P\zzLine.ap20 is not open in TIA any more. Open it in TIA, then try again.')
            'connect, the repo records another path' = @(
                ('The repo C:\Projects\zzLine belongs to the project at C:\Old\zzLine.ap20, and this project is at C:\P\zzLine.ap20: exports and commits of the two would mix. ' +
                 'Nothing was changed. Ask the user which it is, then call this tool again: the same project, moved (moved: true keeps the repo and records the new path), ' +
                 'or a different project (repo: "<other name>" gives it its own repo).')
                ('The repo C:\Projects\zzLine belongs to the project at C:\Old\zzLine.ap20, and this project is at C:\P\zzLine.ap20: exports and commits of the two would mix. ' +
                 'Nothing was changed. Have an agent connect to it, and tell it whether this is the same project, moved, or a different one; then try again.'))
            'export of a kind that does not export' = @(
                "Kind master_copy cannot be exported. $script:LibraryKindNote"
                'Kind master_copy cannot be exported.')
        }
        foreach ($mode in 'mcp', 'report-run', 'vc-ui') {
            Initialize-BridgeContext @{ projectsRoot = (Join-Path $TestDrive 'projects'); maxResponseChars = 20000 }
            $script:Bridge.clientMode = $mode
            $texts = Get-NextStepTexts
            @($texts.Keys | Sort-Object) -join ',' | Should Be (@($want.Keys | Sort-Object) -join ',')
            foreach ($k in $texts.Keys) { "${mode}: $($texts[$k])" | Should Be "${mode}: $($want[$k][[int](-not $agent[$mode])])" }
        }
    }

    It 'names a global library that is not open, and how to open it, for each reader' {
        function Get-TiaProject { [pscustomobject]@{ ProjectLibrary = $null } }
        foreach ($mode in 'mcp', 'report-run', 'vc-ui') {
            Initialize-BridgeContext @{ projectsRoot = (Join-Path $TestDrive 'projects'); maxResponseChars = 20000 }
            $script:Bridge.clientMode = $mode
            $next = $(if ($agent[$mode]) { 'Use library_open.' } else { 'Open it in TIA, then try again.' })
            "${mode}: $(Get-ThrownText { Get-TiaLibrary 'Lib' })" | Should Be "${mode}: Global library 'Lib' is not open. Open: none. $next"
        }
    }
}
